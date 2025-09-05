"""CRUD para manejar las operaciones en la base de datos de variantes"""

import logging
import uuid
from typing import List
from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models import VarianteProducto
from app.schemas import VarianteCreate, VarianteOut
from app.cache.cache_for_variants import (
    get_variants_from_cache,
    set_variants_cache,
    get_variant_from_cache_by_id,
    set_variant_cache_by_id,
    get_variant_search_cache,
    set_variant_search_cache,
)
from app.cache.cache_utils import (
    invalidate_cache,
    invalidate_pattern,
    DEFAULT_TTL,
    VARIANT,
    VARIANTS,
)

logger = logging.getLogger(__name__)


def list_variants(db: Session) -> List[VarianteOut]:
    """Devuelve todas las variantes, intentando primero el cache."""
    variants = get_variants_from_cache()
    if variants is not None:
        logger.info("Cache HIT: variantes desde Redis")
        return variants

    logger.info("Cache MISS: consultando base de datos")

    orm_list = db.query(VarianteProducto).all()
    out_list = [VarianteOut.model_validate(c) for c in orm_list]
    set_variants_cache(out_list, ttl=DEFAULT_TTL)
    return out_list


def get_variant_by_id(db: Session, variant_id: int) -> VarianteOut:
    """Devuelve una variante por ID, con cache individual."""
    variante = get_variant_from_cache_by_id(variant_id)
    if variante:
        logger.info("Cache HIT: VARIANTE %s desde Redis", variant_id)
        return variante

    orm_variant = (
        db.query(VarianteProducto).filter(VarianteProducto.id == variant_id).first()
    )
    if not orm_variant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Variante Producto {variant_id} no encontrada",
        )
    out = VarianteOut.model_validate(orm_variant)
    set_variant_cache_by_id(out, ttl=DEFAULT_TTL)
    return out


def get_variant_by_sku(
    db: Session, search_sku: str, limit: int = 20
) -> List[VarianteOut]:
    """Busca variantes que contengan el SKU, ignorando mayúsculas y ordenando."""
    cache_key = f"{search_sku}|{limit}"
    cached = get_variant_search_cache(cache_key)

    if cached:
        logger.info("Cache HIT: búsqueda '%s' en Redis", search_sku)
        return cached

    logger.info("Cache MISS: búsqueda '%s' en base de datos", search_sku)

    orm_list = (
        db.query(VarianteProducto)
        .filter(func.lower(VarianteProducto.sku).like(f"%{search_sku.lower()}%"))
        .order_by(VarianteProducto.sku.asc())
        .limit(limit)
        .all()
    )

    if not orm_list:
        # mejor devolver [] o 404 según tu política; aquí devuelvo [] por UX
        return []

    out = [VarianteOut.model_validate(variant) for variant in orm_list]
    set_variant_search_cache(out, search_sku)
    return out


import uuid
import random
import re


def generar_sku(producto_id: int, color: str, talla: str) -> str:
    """Genera un SKU único basado en producto, números del color y talla"""
    # Extraer solo números del color
    numeros = re.sub(r"\D", "", color)

    # Si hay números, elegir 3 al azar, si no, usar 'XXX'
    if numeros:
        digitos_random = "".join(random.sample(numeros, min(3, len(numeros))))
    else:
        digitos_random = "XXX"

    return f"P{producto_id}-{digitos_random}-{talla[:3].upper()}-{uuid.uuid4().hex[:6].upper()}"


def create_variant(db: Session, variant: VarianteCreate) -> VarianteOut:
    """Crear una variante, verificando que no exista duplicado y generando SKU automáticamente."""
    # validar que venga producto_id
    if not getattr(variant, "producto_id", None):
        raise HTTPException(
            status_code=400, detail="producto_id es requerido para crear la variante"
        )

    exists = (
        db.query(VarianteProducto)
        .filter_by(
            producto_id=variant.producto_id, color=variant.color, talla=variant.talla
        )
        .first()
    )

    if exists:
        raise HTTPException(
            status_code=400,
            detail="Ya existe una variante con ese color y talla para el producto.",
        )
    # Generar SKU y reintentar si por alguna casualidad choca con unique
    max_attempts = 3
    sku = None
    for attempt in range(max_attempts):
        sku_candidate = generar_sku(variant.producto_id, variant.color, variant.talla)
        # check quickly if sku exists
        if not db.query(VarianteProducto).filter_by(sku=sku_candidate).first():
            sku = sku_candidate
            break

    if not sku:
        raise HTTPException(
            status_code=500, detail="No se pudo generar un SKU único, intente de nuevo"
        )

    new = VarianteProducto(
        color=variant.color,
        talla=variant.talla,
        stock_variante_producto=variant.stock_variante_producto,
        producto_id=variant.producto_id,
        sku=sku,
    )
    try:
        db.add(new)
        db.commit()
        db.refresh(new)
    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError creando variante")
        raise HTTPException(
            status_code=409, detail="Conflicto de integridad al crear la variante"
        ) from e

    invalidate_cache(resource=VARIANTS)
    new_out = VarianteOut.model_validate(new)
    set_variant_cache_by_id(new_out, ttl=DEFAULT_TTL)
    invalidate_pattern(resource=VARIANTS, pattern_suffix="search:*")
    return new_out


def update_variant_by_id(
    db: Session, variant_id: int, variant: VarianteCreate
) -> VarianteOut:
    """Actualiza una variante existente, validando unicidad y regenerando SKU si es necesario."""
    orm_variant = db.query(VarianteProducto).filter_by(id=variant_id).first()

    if not orm_variant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Variante con ID {variant_id} no encontrada.",
        )

    producto_id = orm_variant.producto_id

    duplicate = (
        db.query(VarianteProducto)
        .filter(
            VarianteProducto.producto_id == producto_id,
            VarianteProducto.color == variant.color,
            VarianteProducto.talla == variant.talla,
            VarianteProducto.id != variant_id,
        )
        .first()
    )

    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ya existe otra variante con ese color y talla para el producto.",
        )

    orm_variant.color = variant.color
    orm_variant.talla = variant.talla
    orm_variant.stock_variante_producto = variant.stock_variante_producto
    orm_variant.sku = generar_sku(
        producto_id=producto_id, color=variant.color, talla=variant.talla
    )

    try:

        db.commit()
        db.refresh(orm_variant)
    except IntegrityError as e:
        db.rollback()
        logger.exception("IntegrityError actualizando variante id=%s", variant_id)
        raise HTTPException(
            status_code=409, detail="Conflicto de integridad al actualizar la variante"
        ) from e

    invalidate_cache(resource=VARIANTS)
    invalidate_cache(resource=VARIANT, resource_id=variant_id)
    updated = VarianteOut.model_validate(orm_variant)
    set_variant_cache_by_id(updated, ttl=DEFAULT_TTL)
    invalidate_pattern(resource=VARIANTS, pattern_suffix="search:*")
    return updated


def delete_variant_by_id(db: Session, variant_id: int) -> None:
    """Elimina una variante y purga su cache."""
    orm_variant = (
        db.query(VarianteProducto).filter(VarianteProducto.id == variant_id).first()
    )
    if not orm_variant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Variante {variant_id} no encontrada",
        )
    db.delete(orm_variant)
    db.commit()

    invalidate_cache(resource=VARIANTS)
    invalidate_cache(resource=VARIANT, resource_id=variant_id)
    invalidate_pattern(resource=VARIANTS, pattern_suffix="search:*")
