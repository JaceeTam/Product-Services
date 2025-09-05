"""Rutas para manejar las operaciones CRUD de variantes."""

from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.auth.security import is_admin
from app.database import SessionLocal

from app.schemas import VarianteCreate, VarianteOut
from app.functions.crud_variants import (
    create_variant,
    list_variants,
    get_variant_by_id,
    get_variant_by_sku,
    update_variant_by_id,
    delete_variant_by_id,
)

router = APIRouter()


def get_db():
    """Genera una sesión de base de datos por solicitud."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/", response_model=List[VarianteOut], tags=["Variants"])
def read_all_variants(db: Session = Depends(get_db)):
    """Listar todas las variantes."""
    return list_variants(db)


@router.get("/search", response_model=List[VarianteOut], tags=["Variants"])
def search_variants(q: str, limit: int = 20, db: Session = Depends(get_db)):
    """
    Buscar variantes por coincidencia parcial en el SKU.
    Query params:
      - q: término de búsqueda (sku parcial)
      - limit: máximo de resultados
    """
    q = (q or "").strip()
    if not q:
        return []  # mejor UX que 404
    limit = max(1, min(limit, 100))
    return get_variant_by_sku(db, q, limit)


@router.get("/{variant_id}", response_model=VarianteOut, tags=["Variants"])
def read_variant_detail(variant_id: int, db: Session = Depends(get_db)):
    """Obtener los detalles de una variante por ID."""
    return get_variant_by_id(db, variant_id)


@router.post("/", response_model=VarianteOut, status_code=201, tags=["Variants"])
def create_new_variant(
    variant_in: VarianteCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """Crear una nueva variante (admin only)."""
    return create_variant(db, variant_in)


@router.put("/{variant_id}", response_model=VarianteOut, tags=["Variants"])
def update_existing_variant(
    variant_id: int,
    variant_in: VarianteCreate,
    db: Session = Depends(get_db),
    _: dict = Depends(is_admin),
):
    """Actualizar una variante existente (admin only)."""
    return update_variant_by_id(db, variant_id, variant_in)


@router.delete("/{variant_id}", status_code=204, tags=["Variants"])
def delete_existing_variant(
    variant_id: int, db: Session = Depends(get_db), _: dict = Depends(is_admin)
):
    """Eliminar una variante (admin only)."""
    delete_variant_by_id(db, variant_id)
    return None
