"""Rutas para manejar las operaciones CRUD de PRODUCTOS."""

from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.auth.security import is_admin
from app.database import SessionLocal
from app.schemas import ProductCreate, ProductOut
from app.functions.crud_products import (
    activate_product,
    deactivate_product,
    list_products,
    list_products_true,
    get_product,
    create_product,
    get_product_by_name,
    update_product_by_id,
    delete_product,
)


router = APIRouter()


def get_db():
    """Genera una sesión de base de datos por solicitud."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/true", response_model=List[ProductOut], tags=["Products"])
def read_all_products_true(db: Session = Depends(get_db)):
    """Listar todos los PRODUCTOS"""
    return list_products_true(db)


@router.get("/search", response_model=List[ProductOut], tags=["Products"])
def search_products(q: str, limit: int = 20, db: Session = Depends(get_db)):
    """
    Buscar productos por coincidencia parcial en el nombre.
    Query params:
      - q: término de búsqueda
      - limit: máximo de resultados (por defecto 20)
    """
    q = (q or "").strip()
    if not q:
        # mejor UX: búsqueda vacía => lista vacía
        return []

    # sanity check del límite
    limit = max(1, min(limit, 100))

    return get_product_by_name(db, q, limit)


@router.get("/{product_id}", response_model=ProductOut, tags=["Products"])
def read_product_detail(product_id: int, db: Session = Depends(get_db)):
    """Obtener los detalles de un producto específico por id."""
    return get_product(db, product_id)


# TO ADMIN


@router.post("/", response_model=ProductOut, status_code=201, tags=["Products"])
def create_new_product(
    product_in: ProductCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """Crear un nuevo producto (admin only)."""
    return create_product(db, product_in)


@router.put("/{product_id}", response_model=ProductOut, tags=["Products"])
def update_existing_product(
    product_id: int,
    product_in: ProductCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """Actualizar un producto existente (admin only)."""
    return update_product_by_id(db, product_id, product_in)


@router.delete("/{product_id}", status_code=204, tags=["Products"])
def delete_existing_product(
    product_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin)
):
    """Eliminar un producto (admin only)."""
    delete_product(db, product_id)
    # no return: 204 No Content


@router.get("/", response_model=List[ProductOut], tags=["Products"])
def read_all_products(
    db: Session = Depends(get_db),
      _: dict = Depends(is_admin)
):
    """Listar todos los PRODUCTOS"""
    return list_products(db)


@router.patch("/{product_id}/deactivate", response_model=ProductOut)
def deactivate_product_endpoint(
    product_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """
    Desactiva (activo=False) un producto existente.
    """
    return deactivate_product(db, product_id)


@router.put(
    "/products/{product_id}/activate",
    response_model=ProductOut,
    status_code=200,
    tags=["Products"],
)
def activar_producto(
    product_id: int,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """
    Endpoint para activar un producto (poner `activo=True`).
    """
    return activate_product(db, product_id)
