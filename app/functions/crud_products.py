"""CRUD para manejar las operaciones en la base de datos de productos"""

import logging
from sqlalchemy.exc import IntegrityError
from typing import List
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session, selectinload
from app.functions.crud_variants import generar_sku
from app.models import ImagenProducto, Producto, VarianteProducto
from app.schemas import ProductCreate, ProductOut

from app.cache.cache_for_products import (
    get_products_from_cache,
    set_products_cache,
    get_product_from_cache_by_id,
    set_product_cache_by_id,
    get_product_search_cache,
    set_product_search_cache,
)
from app.cache.cache_utils import (
    invalidate_cache,
    invalidate_pattern,
    DEFAULT_TTL,
    PRODUCT,
    PRODUCTS,
)

logger = logging.getLogger(__name__)


def list_products_true(db: Session) -> List[ProductOut]:
    """Devuelve todas los productos, intentando primero el cache."""
    cached = get_products_from_cache()
    if cached:
        logger.info("Cache HIT: productos desde Redis")
        return cached

    logger.info("Cache MISS: consultando base de datos")

    # orm_list = db.query(Producto).all()
    orm_list = (
        db.query(Producto)
        .options(
            selectinload(Producto.categoria),
            selectinload(Producto.variantes),
            selectinload(Producto.imagenes),
        )
        .filter(Producto.activo == True)
        .all()
    )
    out = [ProductOut.model_validate(p) for p in orm_list]
    set_products_cache(out, ttl=DEFAULT_TTL, suffix="active")
    return out


def get_product(db: Session, product_id: int) -> ProductOut:
    """Devuelve una producto por ID, con cache individual."""
    cached = get_product_from_cache_by_id(product_id)
    if cached:
        logger.info("Cache HIT: producto %s desde Redis", product_id)
        return cached

    # orm_product = db.query(Producto).filter(Producto.id == product_id).first()
    orm_product = (
        db.query(Producto)
        .options(
            selectinload(Producto.categoria),
            selectinload(Producto.variantes),
            selectinload(Producto.imagenes),
        )
        .filter(Producto.id == product_id)
        .first()
    )

    if not orm_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )
    out = ProductOut.model_validate(orm_product)
    set_product_cache_by_id(out, ttl=DEFAULT_TTL)
    return out


def get_product_by_name(
    db: Session, search_term: str, limit: int = 20
) -> List[ProductOut]:
    """Busca productos que contengan el término en su nombre, ignorando mayúsculas y ordenando."""
    cache_key = f"{search_term}|{limit}"
    cached = get_product_search_cache(cache_key)

    if cached:
        logger.info("Cache HIT: búsqueda '%s' en Redis", search_term)
        return cached

    logger.info("Cache MISS: búsqueda '%s' en base de datos", search_term)

    orm_list = (
        db.query(Producto)
        .options(
            selectinload(Producto.categoria),
            selectinload(Producto.variantes),
            selectinload(Producto.imagenes),
        )
        .filter(func.lower(Producto.nombre_producto).like(f"%{search_term.lower()}%"))
        .order_by(Producto.nombre_producto.asc())
        .limit(limit)
        .all()
    )

    if not orm_list:
        return []

    out = [ProductOut.model_validate(p) for p in orm_list]
    set_product_search_cache(out, cache_key)
    return out


# TO ADMIN


def create_product(db: Session, product_in: ProductCreate) -> ProductOut:
    """Crea un nuevo producto con variantes e imágenes, invalidando caché."""
    existing_product = (
        db.query(Producto).filter_by(nombre_producto=product_in.nombre_producto).first()
    )
    if existing_product:
        raise HTTPException(
            status_code=400,
            detail=f"Ya existe un producto con el nombre '{product_in.nombre_producto}'",
        )
    try:
        # Crear producto base (sin variantes ni imágenes todavía)
        new = Producto(**product_in.dict(exclude={"variantes", "imagenes"}))
        db.add(new)
        db.flush()

        # Crear variantes si vienen
        if product_in.variantes:
            for variante_in in product_in.variantes:
                variante_data = variante_in.dict()
                variante_data["producto_id"] = new.id
                variante_data["sku"] = generar_sku(
                    new.id, variante_data["color"], variante_data["talla"]
                )
                new_variante = VarianteProducto(**variante_data)
                db.add(new_variante)

        # Crear imágenes si vienen
        if product_in.imagenes:
            for img_in in product_in.imagenes:
                img_data = img_in.dict()
                img_data["producto_id"] = new.id
                new_img = ImagenProducto(**img_data)
                db.add(new_img)

        db.commit()
        db.refresh(new)
    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError creando producto")
        raise HTTPException(
            status_code=409, detail="Conflicto de integridad al crear el producto"
        ) from e

    invalidate_cache(resource=PRODUCTS)
    invalidate_pattern(resource=PRODUCTS, pattern_suffix="search:*")

    # Asegurarse de incluir las variantes si el modelo lo requiere
    new_out = ProductOut.model_validate(new)
    set_product_cache_by_id(new_out, ttl=DEFAULT_TTL)

    return new_out


def update_product_by_id(
    db: Session, product_id: int, product_in: ProductCreate
) -> ProductOut:
    """Actualiza un producto existente y limpia su caché."""

    orm_product = db.query(Producto).filter(Producto.id == product_id).first()

    if not orm_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    try:
        # Actualizar campos básicos (excluir relaciones)
        for k, v in product_in.dict(
            exclude_unset=True, exclude={"variantes", "imagenes"}
        ).items():
            setattr(orm_product, k, v)

        # Imágenes: solo si vienen en la petición
        if product_in.imagenes is not None:
            orm_product.imagenes.clear()
            if len(product_in.imagenes) > 0:
                for img in product_in.imagenes:
                    # img es del schema ImagenCreate, que tiene url_imagen
                    orm_product.imagenes.append(ImagenProducto(**img.dict()))

        # Variantes: solo si vienen en la petición
        if product_in.variantes is not None:
            orm_product.variantes.clear()
            if len(product_in.variantes) > 0:
                for var in product_in.variantes:
                    sku_value = getattr(var, "sku", None)
                    if not sku_value:
                        sku_value = generar_sku(product_id, var.color, var.talla)
                    orm_product.variantes.append(
                        VarianteProducto(
                            talla=var.talla,
                            color=var.color,
                            stock_variante_producto=var.stock_variante_producto,
                            sku=sku_value,
                        )
                    )

        db.commit()
        db.refresh(orm_product)

    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError actualizando producto id=%s", product_id)
        raise HTTPException(...) from e

    invalidate_cache(resource=PRODUCTS)
    invalidate_cache(resource=PRODUCT, resource_id=product_id)
    invalidate_pattern(resource=PRODUCTS, pattern_suffix="search:*")

    out = ProductOut.model_validate(orm_product)
    set_product_cache_by_id(out, ttl=DEFAULT_TTL)
    return out


def delete_product(db: Session, product_id: int) -> None:
    """Elimina un producto existente y limpia su caché."""

    orm_product = db.query(Producto).filter(Producto.id == product_id).first()
    if not orm_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    db.delete(orm_product)
    db.commit()

    # Limpiar cachés relacionadas
    invalidate_cache(resource=PRODUCTS)
    invalidate_cache(resource=PRODUCT, resource_id=product_id)
    invalidate_pattern(resource=PRODUCTS, pattern_suffix="search:*")


def list_products(db: Session) -> List[ProductOut]:
    """Devuelve todas los productos, intentando primero el cache."""
    cached = get_products_from_cache()
    if cached:
        logger.info("Cache HIT: productos desde Redis")
        return cached

    logger.info("Cache MISS: consultando base de datos")

    # orm_list = db.query(Producto).all()
    orm_list = (
        db.query(Producto)
        .options(
            selectinload(Producto.categoria),
            selectinload(Producto.variantes),
            selectinload(Producto.imagenes),
        )
        .all()
    )
    out = [ProductOut.model_validate(p) for p in orm_list]
    set_products_cache(out, ttl=DEFAULT_TTL, suffix="all")
    return out


def deactivate_product(db: Session, product_id: int) -> ProductOut:
    """Desactiva (pone en False) un producto existente y limpia su caché."""

    orm_product = db.query(Producto).filter(Producto.id == product_id).first()
    if not orm_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    try:
        orm_product.activo = False
        db.commit()
        db.refresh(orm_product)
    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError desactivando producto id=%s", product_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Error de integridad al desactivar el producto",
        ) from e

    # Limpiar cachés relacionadas
    invalidate_cache(resource=PRODUCTS)
    invalidate_cache(resource=PRODUCT, resource_id=product_id)
    invalidate_pattern(resource=PRODUCTS, pattern_suffix="search:*")

    out = ProductOut.model_validate(orm_product)
    set_product_cache_by_id(out, ttl=DEFAULT_TTL)

    return out


def activate_product(db: Session, product_id: int) -> ProductOut:
    """Activa (pone en True) un producto existente y limpia su caché."""

    orm_product = db.query(Producto).filter(Producto.id == product_id).first()
    if not orm_product:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    try:
        orm_product.activo = True
        db.commit()
        db.refresh(orm_product)
    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError activando producto id=%s", product_id)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Error de integridad al activar el producto",
        ) from e

    # Limpiar cachés relacionadas
    invalidate_cache(resource=PRODUCTS)
    invalidate_cache(resource=PRODUCT, resource_id=product_id)
    invalidate_pattern(resource=PRODUCTS, pattern_suffix="search:*")

    out = ProductOut.model_validate(orm_product)
    set_product_cache_by_id(out, ttl=DEFAULT_TTL)

    return out
