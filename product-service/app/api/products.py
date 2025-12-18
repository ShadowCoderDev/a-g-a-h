"""Product API endpoints"""
from fastapi import APIRouter, Depends, HTTPException, status, Query
from typing import Optional, List
from datetime import datetime
from decimal import Decimal
from bson import ObjectId
from bson.errors import InvalidId

from app.core.database import get_database
from app.core.auth import get_admin_user, get_optional_user
from app.schemas.product import (
    ProductCreate,
    ProductUpdate,
    ProductResponse,
    ProductListResponse,
    ProductStockResponse,
    PaginatedResponse,
)

router = APIRouter()


def product_to_response(product: dict) -> dict:
    """Convert MongoDB document to response format"""
    return {
        "id": str(product["_id"]),
        "name": product["name"],
        "description": product.get("description"),
        "price": Decimal(str(product["price"])),
        "stockQuantity": product["stockQuantity"],
        "category": product["category"],
        "sku": product["sku"],
        "isActive": product.get("isActive", True),
        "createdAt": product["createdAt"],
        "updatedAt": product["updatedAt"],
    }


@router.get("/", response_model=PaginatedResponse)
async def list_products(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    category: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    in_stock: Optional[bool] = None,
    is_active: Optional[bool] = None,
):
    """
    List products with optional filtering.
    Public endpoint.
    """
    db = get_database()
    
    # Build filter
    filter_query = {}
    
    if category:
        filter_query["category"] = category
    
    if min_price is not None:
        filter_query["price"] = {"$gte": min_price}
    
    if max_price is not None:
        if "price" in filter_query:
            filter_query["price"]["$lte"] = max_price
        else:
            filter_query["price"] = {"$lte": max_price}
    
    if in_stock is not None:
        if in_stock:
            filter_query["stockQuantity"] = {"$gt": 0}
        else:
            filter_query["stockQuantity"] = 0
    
    if is_active is not None:
        filter_query["isActive"] = is_active
    
    # Count total
    total = await db.products.count_documents(filter_query)
    
    # Get paginated results
    skip = (page - 1) * page_size
    cursor = db.products.find(filter_query).sort("createdAt", -1).skip(skip).limit(page_size)
    products = await cursor.to_list(length=page_size)
    
    results = [
        ProductListResponse(
            id=str(p["_id"]),
            name=p["name"],
            price=Decimal(str(p["price"])),
            stockQuantity=p["stockQuantity"],
            category=p["category"],
            sku=p["sku"],
            isActive=p.get("isActive", True),
        ).model_dump()
        for p in products
    ]
    
    return PaginatedResponse(
        count=total,
        next=f"?page={page+1}&page_size={page_size}" if skip + page_size < total else None,
        previous=f"?page={page-1}&page_size={page_size}" if page > 1 else None,
        results=results,
    )


@router.post("/", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
async def create_product(
    product: ProductCreate,
    admin_user: dict = Depends(get_admin_user),
):
    """
    Create a new product.
    Requires admin authentication.
    """
    db = get_database()
    
    # Check SKU uniqueness
    existing = await db.products.find_one({"sku": product.sku})
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A product with this SKU already exists"
        )
    
    now = datetime.utcnow()
    product_dict = {
        **product.model_dump(),
        "price": float(product.price),
        "createdAt": now,
        "updatedAt": now,
    }
    
    result = await db.products.insert_one(product_dict)
    product_dict["_id"] = result.inserted_id
    
    return product_to_response(product_dict)


@router.get("/search/", response_model=PaginatedResponse)
async def search_products(
    q: Optional[str] = None,
    category: Optional[str] = None,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    in_stock: Optional[bool] = None,
    is_active: Optional[bool] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    """
    Search products by name, description, category.
    Public endpoint.
    """
    db = get_database()
    
    filter_query = {}
    
    # Text search
    if q:
        filter_query["$or"] = [
            {"name": {"$regex": q, "$options": "i"}},
            {"description": {"$regex": q, "$options": "i"}},
        ]
    
    if category:
        filter_query["category"] = category
    
    if min_price is not None:
        filter_query["price"] = {"$gte": min_price}
    
    if max_price is not None:
        if "price" in filter_query:
            filter_query["price"]["$lte"] = max_price
        else:
            filter_query["price"] = {"$lte": max_price}
    
    if in_stock is not None:
        if in_stock:
            filter_query["stockQuantity"] = {"$gt": 0}
        else:
            filter_query["stockQuantity"] = 0
    
    if is_active is not None:
        filter_query["isActive"] = is_active
    
    total = await db.products.count_documents(filter_query)
    
    skip = (page - 1) * page_size
    cursor = db.products.find(filter_query).sort("createdAt", -1).skip(skip).limit(page_size)
    products = await cursor.to_list(length=page_size)
    
    results = [
        ProductListResponse(
            id=str(p["_id"]),
            name=p["name"],
            price=Decimal(str(p["price"])),
            stockQuantity=p["stockQuantity"],
            category=p["category"],
            sku=p["sku"],
            isActive=p.get("isActive", True),
        ).model_dump()
        for p in products
    ]
    
    return PaginatedResponse(
        count=total,
        next=f"?page={page+1}&page_size={page_size}" if skip + page_size < total else None,
        previous=f"?page={page-1}&page_size={page_size}" if page > 1 else None,
        results=results,
    )


@router.get("/{product_id}/stock/", response_model=ProductStockResponse)
async def get_product_stock(product_id: str):
    """
    Get product stock information.
    Public endpoint (needed by Order Service).
    """
    db = get_database()
    
    try:
        oid = ObjectId(product_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Product not found")
    
    product = await db.products.find_one({"_id": oid, "isActive": True})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    return ProductStockResponse(
        product_id=str(product["_id"]),
        stock_quantity=product["stockQuantity"],
        in_stock=product["stockQuantity"] > 0,
        available=product.get("isActive", True) and product["stockQuantity"] > 0,
    )


@router.get("/{product_id}/", response_model=ProductResponse)
async def get_product(product_id: str):
    """
    Get product by ID.
    Public endpoint.
    """
    db = get_database()
    
    try:
        oid = ObjectId(product_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Product not found")
    
    product = await db.products.find_one({"_id": oid})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    return product_to_response(product)


@router.put("/{product_id}/", response_model=ProductResponse)
@router.patch("/{product_id}/", response_model=ProductResponse)
async def update_product(
    product_id: str,
    product_update: ProductUpdate,
    admin_user: dict = Depends(get_admin_user),
):
    """
    Update a product.
    Requires admin authentication.
    """
    db = get_database()
    
    try:
        oid = ObjectId(product_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Product not found")
    
    product = await db.products.find_one({"_id": oid})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    # Check SKU uniqueness if changing
    update_data = product_update.model_dump(exclude_unset=True)
    if "sku" in update_data:
        existing = await db.products.find_one({"sku": update_data["sku"], "_id": {"$ne": oid}})
        if existing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A product with this SKU already exists"
            )
    
    if "price" in update_data:
        update_data["price"] = float(update_data["price"])
    
    update_data["updatedAt"] = datetime.utcnow()
    
    await db.products.update_one({"_id": oid}, {"$set": update_data})
    
    updated = await db.products.find_one({"_id": oid})
    return product_to_response(updated)


@router.delete("/{product_id}/", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: str,
    admin_user: dict = Depends(get_admin_user),
):
    """
    Soft delete a product (set isActive=False).
    Requires admin authentication.
    """
    db = get_database()
    
    try:
        oid = ObjectId(product_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Product not found")
    
    product = await db.products.find_one({"_id": oid})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    
    await db.products.update_one(
        {"_id": oid},
        {"$set": {"isActive": False, "updatedAt": datetime.utcnow()}}
    )
    
    return None
