from typing import List
from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session
from app.auth.security import is_admin
from app.database import SessionLocal
from app.functions.crud_images import (
    create_image_for_product,
    create_images_for_product,
    get_image_by_id,
    list_images_by_product,
)
from app.schemas import ImagenCreate, ImagenOut

router = APIRouter()


def get_db():
    """Genera una sesión de base de datos por solicitud."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/producto/{product_id}", response_model=List[ImagenOut])
def listar_imagenes_por_producto(
    product_id: int,
    db: Session = Depends(get_db),
):
    """
    Devuelve todas las imágenes asociadas a un producto específico.
    """
    return list_images_by_product(db, product_id)


@router.get("/{image_id}", response_model=ImagenOut)
def obtener_imagen_por_id(
    image_id: int,
    db: Session = Depends(get_db),
):
    """
    Devuelve una imagen por su ID.
    """
    return get_image_by_id(db, image_id)


@router.post(
    "/producto/{product_id}",
    response_model=ImagenOut,
    status_code=status.HTTP_201_CREATED,
)
def crear_imagen_para_producto(
    product_id: int,
    imagen_in: ImagenCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """
    Crea una nueva imagen para un producto específico.
    """
    return create_image_for_product(db, product_id, imagen_in)


@router.post(
    "/producto/{product_id}/bulk",
    response_model=List[ImagenOut],
    status_code=status.HTTP_201_CREATED,
)
def crear_varias_imagenes_para_producto(
    product_id: int,
    imagenes_in: List[ImagenCreate],
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """
    Crea varias imágenes en modo bulk para un producto.
    """
    return create_images_for_product(db, product_id, imagenes_in)
