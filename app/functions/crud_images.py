"""CRUD para imágenes de producto (crear + obtener)."""

import logging
from typing import List
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.models import Producto, ImagenProducto
from app.schemas import ImagenCreate, ImagenOut

logger = logging.getLogger(__name__)


def list_images_by_product(db: Session, product_id: int) -> List[ImagenOut]:
    """
    Devuelve todas las imágenes asociadas a un producto.
    No usa cache.
    """
    # Verificar que el producto exista
    producto = db.query(Producto).filter(Producto.id == product_id).first()
    if not producto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    orm_list = (
        db.query(ImagenProducto)
        .filter(ImagenProducto.producto_id == product_id)
        .order_by(ImagenProducto.id.asc())
        .all()
    )
    return [ImagenOut.model_validate(img) for img in orm_list]


def get_image_by_id(db: Session, image_id: int) -> ImagenOut:
    """
    Devuelve una imagen por su ID.
    """
    orm_img = db.query(ImagenProducto).filter(ImagenProducto.id == image_id).first()
    if not orm_img:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Imagen {image_id} no encontrada",
        )
    return ImagenOut.model_validate(orm_img)


def create_image_for_product(
    db: Session, product_id: int, imagen_in: ImagenCreate
) -> ImagenOut:
    """
    Crea una imagen para un producto (una sola).
    Valida que el producto exista y maneja IntegrityError.
    """
    producto = db.query(Producto).filter(Producto.id == product_id).first()
    if not producto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    img_data = imagen_in.dict()
    img_data["producto_id"] = product_id

    new_img = ImagenProducto(**img_data)
    try:
        db.add(new_img)
        db.commit()
        db.refresh(new_img)
    except IntegrityError as e:
        db.rollback()
        logger.exception(
            "IntegrityError creando imagen para producto id=%s", product_id
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflicto de integridad al crear la imagen",
        ) from e

    return ImagenOut.model_validate(new_img)


def create_images_for_product(
    db: Session, product_id: int, imagenes_in: List[ImagenCreate]
) -> List[ImagenOut]:
    """
    Crea varias imágenes para un producto en modo bulk.
    Si ocurre un error de integridad se hace rollback y se devuelve 409.
    """
    producto = db.query(Producto).filter(Producto.id == product_id).first()
    if not producto:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Producto {product_id} no encontrado",
        )

    new_images = []
    try:
        for img_in in imagenes_in:
            img_data = img_in.dict()
            img_data["producto_id"] = product_id
            new_img = ImagenProducto(**img_data)
            db.add(new_img)
            new_images.append(new_img)
        db.commit()
        # refrescar objetos para obtener created_at y id
        for img in new_images:
            db.refresh(img)
    except IntegrityError as e:
        db.rollback()
        logger.exception(
            "IntegrityError creando imágenes para producto id=%s", product_id
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Conflicto de integridad al crear las imágenes",
        ) from e

    return [ImagenOut.model_validate(img) for img in new_images]
