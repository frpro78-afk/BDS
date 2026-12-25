# ============================================================
# BDS — BIG DADDY SHOP  |  Single-file FastAPI backend
# ============================================================
import os, io, json, base64, secrets, random, string
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, List

from fastapi import FastAPI, Depends, HTTPException, status, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import (create_engine, Column, Integer, String, Boolean,
                        DateTime, Text, ForeignKey, Index, Float)
from sqlalchemy.orm import sessionmaker, DeclarativeBase, relationship, Session
from passlib.context import CryptContext
from jose import jwt, JWTError
import qrcode

# ---------------- CONFIG ----------------
class Cfg:
    APP_NAME = "BDS Big Daddy Shop"
    ENVIRONMENT = os.getenv("ENVIRONMENT", "development")
    JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret-change-this-min-32-characters-long")
    JWT_EXPIRE_MIN = int(os.getenv("JWT_EXPIRE_MINUTES", "10080"))

    RAW_DB = os.getenv("DATABASE_URL", "sqlite:///./bds.db")
    # Render Postgres gives postgres:// — SQLAlchemy wants postgresql://
    DATABASE_URL = RAW_DB.replace("postgres://", "postgresql://", 1)

    ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "admin@bds.in").lower()
    ADMIN_INITIAL_PASSWORD = os.getenv("ADMIN_INITIAL_PASSWORD", "HR1904")

    UPI_VPA = os.getenv("UPI_VPA", "Harshsinghs@fam")
    PAYMENT_MODE = os.getenv("PAYMENT_MODE", "sandbox")   # sandbox | razorpay | cashfree
    UPI_EXPIRY_SEC = int(os.getenv("UPI_EXPIRY_SECONDS", "180"))
    COD_ADVANCE_PAISE = int(os.getenv("COD_ADVANCE_PAISE", "11000"))  # ₹110
    UPI_DISCOUNT_PAISE = int(os.getenv("UPI_DISCOUNT_PAISE", "5000")) # ₹50
    BDS_MULTIPLIER = 0.60   # pay 60% of MRP => 40% off

cfg = Cfg()

# ---------------- DATABASE ----------------
engine = create_engine(
    cfg.DATABASE_URL,
    connect_args={"check_same_thread": False} if cfg.DATABASE_URL.startswith("sqlite") else {},
    pool_pre_ping=True,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

class Base(DeclarativeBase):
    pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ---------------- MODELS ----------------
class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    full_name = Column(String, nullable=False)
    role = Column(String, default="customer")
    created_at = Column(DateTime, default=datetime.utcnow)

class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True)
    brand = Column(String, index=True, nullable=False)
    name = Column(String, nullable=False)
    category = Column(String, index=True)
    description = Column(Text, default="")
    ingredients = Column(Text, default="")
    nutrition_json = Column(Text, default="{}")
    directions = Column(Text, default="")
    allergens = Column(Text, default="")
    manufacturer = Column(String, default="")
    image_url = Column(String, default="")
    gallery_json = Column(Text, default="[]")
    featured = Column(Boolean, default=False)
    enabled = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    variants = relationship("Variant", back_populates="product", cascade="all, delete-orphan")
    reviews = relationship("Review", back_populates="product", cascade="all, delete-orphan")

class Variant(Base):
    __tablename__ = "product_variants"
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    sku = Column(String, unique=True, index=True)
    size = Column(String, default="")
    flavour = Column(String, default="")
    mrp_paise = Column(Integer, nullable=False)
    price_paise = Column(Integer, nullable=False)
    stock = Column(Integer, default=0)
    enabled = Column(Boolean, default=True)
    product = relationship("Product", back_populates="variants")
    batches = relationship("Batch", back_populates="variant", cascade="all, delete-orphan")

class Batch(Base):
    __tablename__ = "inventory_batches"
    id = Column(Integer, primary_key=True)
    variant_id = Column(Integer, ForeignKey("product_variants.id"), nullable=False)
    batch_number = Column(String, nullable=False)
    manufacturing_date = Column(DateTime, nullable=True)
    expiry_date = Column(DateTime, nullable=False)
    quantity = Column(Integer, default=0)
    variant = relationship("Variant", back_populates="batches")
    __table_args__ = (Index("ix_batch_expiry", "variant_id", "expiry_date"),)

class Order(Base):
    __tablename__ = "orders"
    id = Column(Integer, primary_key=True)
    order_code = Column(String, unique=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    full_name = Column(String, default="")
    email = Column(String, default="")
    phone = Column(String, default="")
    line1 = Column(String, default="")
    line2 = Column(String, default="")
    city = Column(String, default="")
    state = Column(String, default="")
    pincode = Column(String, default="")
    subtotal_paise = Column(Integer, default=0)
    bds_discount_paise = Column(Integer, default=0)
    upi_extra_discount_paise = Column(Integer, default=0)
    shipping_paise = Column(Integer, default=0)
    total_paise = Column(Integer, default=0)
    advance_paid_paise = Column(Integer, default=0)
    cod_remaining_paise = Column(Integer, default=0)
    payment_method = Column(String, default="upi")
    payment_status = Column(String, default="pending")
    status = Column(String, default="pending")
    status_timestamps = Column(Text, default="{}")
    estimated_delivery = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    payments = relationship("Payment", back_populates="order", cascade="all, delete-orphan")

class OrderItem(Base):
    __tablename__ = "order_items"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    variant_id = Column(Integer, ForeignKey("product_variants.id"), nullable=False)
    product_name = Column(String, default="")
    brand = Column(String, default="")
    size = Column(String, default="")
    flavour = Column(String, default="")
    quantity = Column(Integer, default=1)
    unit_mrp_paise = Column(Integer, nullable=False)
    unit_price_paise = Column(Integer, nullable=False)
    batch_number = Column(String, default="")
    order = relationship("Order", back_populates="items")

class Payment(Base):
    __tablename__ = "payments"
    id = Column(Integer, primary_key=True)
    order_id = Column(Integer, ForeignKey("orders.id"), nullable=False)
    method = Column(String, nullable=False)
    amount_paise = Column(Integer, nullable=False)
    status = Column(String, default="pending")
    transaction_ref = Column(String, index=True, default="")
    upi_vpa = Column(String, default="")
    qr_data_url = Column(Text, default="")
    qr_payload = Column(Text, default="")
    expires_at = Column(DateTime, nullable=True)
    verified_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    order = relationship("Order", back_populates="payments")

class Review(Base):
    __tablename__ = "reviews"
    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    rating = Column(Integer, nullable=False)
    title = Column(String, default="")
    body = Column(Text, default="")
    verified_purchase = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class Address(Base):
    __tablename__ = "addresses"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    full_name = Column(String, default="")
    phone = Column(String, default="")
    line1 = Column(String, default="")
    line2 = Column(String, default="")
    city = Column(String, default="")
    state = Column(String, default="")
    pincode = Column(String, default="")
    is_default = Column(Boolean, default=False)

class AdminLog(Base):
    __tablename__ = "admin_logs"
    id = Column(Integer, primary_key=True)
    admin_id = Column(Integer, ForeignKey("users.id"))
    action = Column(String)
    meta = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

# ---------------- AUTH ----------------
pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_pw(p): return pwd_ctx.hash(p)
def verify_pw(p, h): return pwd_ctx.verify(p, h)

def make_token(user: User) -> str:
    payload = {
        "sub": str(user.id), "email": user.email, "role": user.role,
        "exp": datetime.utcnow() + timedelta(minutes=cfg.JWT_EXPIRE_MIN),
    }
    return jwt.encode(payload, cfg.JWT_SECRET, algorithm="HS256")

def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, cfg.JWT_SECRET, algorithms=["HS256"])
    except JWTError:
        raise HTTPException(401, "Invalid or expired token")

def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated")
    data = decode_token(auth.split(" ", 1)[1])
    user = db.query(User).filter(User.id == int(data["sub"])).first()
    if not user:
        raise HTTPException(401, "User not found")
    return user

def get_current_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admin access required")
    return user

# ---------------- SCHEMAS ----------------
class SignupIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    confirm_password: str

class LoginIn(BaseModel):
    email: EmailStr
    password: str

class AdminLoginIn(BaseModel):
    email: EmailStr
    password: str
    admin_secret: str

class VariantIn(BaseModel):
    size: str = ""
    flavour: str = ""
    mrp_paise: int
    stock: int = 0

class ProductIn(BaseModel):
    brand: str
    name: str
    category: str
    description: str = ""
    ingredients: str = ""
    nutrition_json: str = "{}"
    directions: str = ""
    allergens: str = ""
    manufacturer: str = ""
    image_url: str = ""
    gallery_json: str = "[]"
    featured: bool = False
    enabled: bool = True
    variants: List[VariantIn] = []

class BatchIn(BaseModel):
    batch_number: str
    manufacturing_date: Optional[str] = None
    expiry_date: str
    quantity: int

class CartItemIn(BaseModel):
    variant_id: int
    quantity: int

class AddressIn(BaseModel):
    full_name: str
    phone: str = ""
    line1: str
    line2: str = ""
    city: str
    state: str
    pincode: str

class CheckoutIn(BaseModel):
    items: List[CartItemIn]
    address: AddressIn
    payment_method: str  # upi | cod

class StatusUpdateIn(BaseModel):
    status: str
    estimated_delivery: Optional[str] = None

class PaymentVerifyIn(BaseModel):
    payment_id: int
    transaction_ref: str

class ReviewIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str = ""
    body: str = ""

# ---------------- PRICING ENGINE ----------------
def compute_bds_price(mrp_paise: int) -> int:
    """BDS price = MRP * 0.60 (40% discount). Integer paise."""
    return int(round(mrp_paise * cfg.BDS_MULTIPLIER))

def compute_totals(items_snapshot: list, payment_method: str, db: Session) -> dict:
    """
    items_snapshot: list of (variant_id, quantity) already validated server-side.
    Returns full paise breakdown. Never trusts frontend prices.
    """
    subtotal = 0
    bds_price_sum = 0
    line_items = []
    for vid, qty in items_snapshot:
        v = db.query(Variant).filter(Variant.id == vid).first()
        if not v or not v.enabled:
            raise HTTPException(400, f"Variant {vid} unavailable")
        if v.stock < qty:
            raise HTTPException(400, f"Only {v.stock} left for variant {vid}")
        p = v.product
        unit_mrp = v.mrp_paise
        unit_bds = compute_bds_price(unit_mrp)
        subtotal += unit_mrp * qty
        bds_price_sum += unit_bds * qty
        line_items.append({
            "variant_id": v.id, "product_name": p.name, "brand": p.brand,
            "size": v.size, "flavour": v.flavour,
            "quantity": qty, "unit_mrp_paise": unit_mrp, "unit_price_paise": unit_bds,
        })
    bds_discount = subtotal - bds_price_sum
    upi_extra = 0
    shipping = 0
    if payment_method == "upi":
        upi_extra = min(cfg.UPI_DISCOUNT_PAISE, bds_price_sum)
    total = bds_price_sum - upi_extra + shipping

    advance_paid = 0
    cod_remaining = 0
    if payment_method == "cod":
        advance_paid = min(cfg.COD_ADVANCE_PAISE, total)
        cod_remaining = total - advance_paid
    else:
        advance_paid = total

    return {
        "line_items": line_items,
        "subtotal_paise": subtotal,
        "bds_discount_paise": bds_discount,
        "upi_extra_discount_paise": upi_extra,
        "shipping_paise": shipping,
        "total_paise": total,
        "advance_paid_paise": advance_paid,
        "cod_remaining_paise": cod_remaining,
    }

# ---------------- UPI QR ----------------
def build_upi_link(amount_paise: int, note: str) -> str:
    amt = amount_paise / 100.0
    # Common UPI deep-link. pn = payee name.
    return (f"upi://pay?pa={cfg.UPI_VPA}&pn=BDS%20Big%20Daddy%20Shop"
            f"&am={amt:.2f}&cu=INR&tn={note}")

def qr_data_url(payload: str) -> str:
    img = qrcode.make(payload)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

def gen_order_code() -> str:
    return "BDS-" + datetime.utcnow().strftime("%Y%m%d") + "-" + "".join(
        random.choices(string.ascii_uppercase + string.digits, k=6))

# ============================================================
#                        FASTAPI APP
# ============================================================
app = FastAPI(title=cfg.APP_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)

# ---------- Health ----------
@app.get("/api/health")
def health():
    return {"ok": True, "app": cfg.APP_NAME, "env": cfg.ENVIRONMENT,
            "payment_mode": cfg.PAYMENT_MODE}

# ---------- Auth ----------
class UserOut(BaseModel):
    id: int; full_name: str; email: str; role: str
    class Config: from_attributes = True

class TokenOut(BaseModel):
    access_token: str; token_type: str = "bearer"; user: UserOut

@app.post("/api/auth/signup", response_model=TokenOut)
def signup(p: SignupIn, db: Session = Depends(get_db)):
    if p.password != p.confirm_password:
        raise HTTPException(400, "Passwords do not match")
    if db.query(User).filter(User.email == p.email.lower()).first():
        raise HTTPException(409, "Email already registered")
    u = User(full_name=p.full_name.strip(), email=p.email.lower(),
             password_hash=hash_pw(p.password), role="customer")
    db.add(u); db.commit(); db.refresh(u)
    return TokenOut(access_token=make_token(u), user=UserOut.model_validate(u))

@app.post("/api/auth/login", response_model=TokenOut)
def login(p: LoginIn, db: Session = Depends(get_db)):
    u = db.query(User).filter(User.email == p.email.lower()).first()
    if not u or not verify_pw(p.password, u.password_hash):
        raise HTTPException(401, "Invalid credentials")
    return TokenOut(access_token=make_token(u), user=UserOut.model_validate(u))

@app.post("/api/auth/admin/login", response_model=TokenOut)
def admin_login(p: AdminLoginIn, db: Session = Depends(get_db)):
    if p.email.lower() != cfg.ADMIN_EMAIL:
        raise HTTPException(403, "Not authorized as admin")
    u = db.query(User).filter(User.email == p.email.lower()).first()
    if not u or not verify_pw(p.password, u.password_hash):
        raise HTTPException(401, "Invalid credentials")
    if p.admin_secret != cfg.ADMIN_INITIAL_PASSWORD:
        raise HTTPException(403, "Invalid admin secret")
    if u.role != "admin":
        raise HTTPException(403, "User is not admin")
    return TokenOut(access_token=make_token(u), user=UserOut.model_validate(u))

@app.get("/api/auth/me", response_model=UserOut)
def me(u: User = Depends(get_current_user)):
    return u

# ---------- Products ----------
class ProductOut(BaseModel):
    id: int; brand: str; name: str; category: str; description: str
    ingredients: str; nutrition_json: str; directions: str; allergens: str
    manufacturer: str; image_url: str; gallery_json: str
    featured: bool; enabled: bool
    variants: list = []
    rating_avg: float = 0.0
    rating_count: int = 0

def serialize_product(p: Product, db: Session) -> dict:
    reviews = db.query(Review).filter(Review.product_id == p.id).all()
    avg = round(sum(r.rating for r in reviews) / len(reviews), 2) if reviews else 0.0
    variants = []
    for v in p.variants:
        if not v.enabled: continue
        # earliest expiry from batches for this variant
        batches = db.query(Batch).filter(Batch.variant_id == v.id,
                                         Batch.quantity > 0).order_by(Batch.expiry_date).all()
        nearest = batches[0] if batches else None
        variants.append({
            "id": v.id, "sku": v.sku, "size": v.size, "flavour": v.flavour,
            "mrp_paise": v.mrp_paise, "price_paise": v.price_paise,
            "stock": v.stock,
            "batch_number": nearest.batch_number if nearest else "",
            "manufacturing_date": nearest.manufacturing_date.isoformat() if nearest and nearest.manufacturing_date else "",
            "expiry_date": nearest.expiry_date.isoformat() if nearest else "",
        })
    return {
        "id": p.id, "brand": p.brand, "name": p.name, "category": p.category,
        "description": p.description, "ingredients": p.ingredients,
        "nutrition_json": p.nutrition_json, "directions": p.directions,
        "allergens": p.allergens, "manufacturer": p.manufacturer,
        "image_url": p.image_url, "gallery_json": p.gallery_json,
        "featured": p.featured, "enabled": p.enabled,
        "variants": variants, "rating_avg": avg, "rating_count": len(reviews),
    }

@app.get("/api/products")
def list_products(category: Optional[str] = None, brand: Optional[str] = None,
                  q: Optional[str] = None, db: Session = Depends(get_db)):
    qry = db.query(Product).filter(Product.enabled == True)
    if category: qry = qry.filter(Product.category == category)
    if brand: qry = qry.filter(Product.brand.ilike(f"%{brand}%"))
    if q: qry = qry.filter((Product.name.ilike(f"%{q}%")) | (Product.brand.ilike(f"%{q}%")))
    prods = qry.order_by(Product.featured.desc(), Product.id.desc()).all()
    return [serialize_product(p, db) for p in prods]

@app.get("/api/products/{pid}")
def get_product(pid: int, db: Session = Depends(get_db)):
    p = db.query(Product).filter(Product.id == pid).first()
    if not p: raise HTTPException(404, "Product not found")
    return serialize_product(p, db)

@app.get("/api/products/{pid}/reviews")
def product_reviews(pid: int, db: Session = Depends(get_db)):
    revs = db.query(Review).filter(Review.product_id == pid).order_by(Review.created_at.desc()).all()
    out = []
    for r in revs:
        u = db.query(User).filter(User.id == r.user_id).first()
        out.append({
            "id": r.id, "rating": r.rating, "title": r.title, "body": r.body,
            "user": u.full_name if u else "Customer",
            "verified_purchase": r.verified_purchase,
            "created_at": r.created_at.isoformat(),
        })
    return out

@app.post("/api/products/{pid}/reviews")
def add_review(pid: int, p: ReviewIn, u: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    prod = db.query(Product).filter(Product.id == pid).first()
    if not prod: raise HTTPException(404, "Product not found")
    # verified_purchase = user has a paid order containing this product
    verified = False
    paid_orders = db.query(Order).filter(Order.user_id == u.id,
                                         Order.payment_status == "paid").all()
    for o in paid_orders:
        for it in o.items:
            v = db.query(Variant).filter(Variant.id == it.variant_id).first()
            if v and v.product_id == pid:
                verified = True; break
        if verified: break
    r = Review(product_id=pid, user_id=u.id, rating=p.rating, title=p.title,
               body=p.body, verified_purchase=verified)
    db.add(r); db.commit(); db.refresh(r)
    return {"ok": True, "id": r.id, "verified_purchase": verified}

# ---------- Pricing preview ----------
@app.post("/api/pricing/preview")
def pricing_preview(body: dict, db: Session = Depends(get_db)):
    items = [(int(i["variant_id"]), int(i["quantity"])) for i in body.get("items", [])]
    method = body.get("payment_method", "upi")
    return compute_totals(items, method, db)

# ---------- Checkout / Orders ----------
@app.post("/api/orders/init")
def orders_init(p: CheckoutIn, u: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    if p.payment_method not in ("upi", "cod"):
        raise HTTPException(400, "Invalid payment method")
    snap = [(it.variant_id, it.quantity) for it in p.items]
    totals = compute_totals(snap, p.payment_method, db)

    # stock decrement (reserve) — atomic per-variant
    for li in totals["line_items"]:
        v = db.query(Variant).filter(Variant.id == li["variant_id"]).first()
        if v.stock < li["quantity"]:
            raise HTTPException(400, "Stock changed, please refresh")
        v.stock -= li["quantity"]
        # pick FIFO batch
        batch = db.query(Batch).filter(Batch.variant_id == v.id,
                                       Batch.quantity > 0).order_by(Batch.expiry_date).first()
        if batch:
            batch.quantity -= li["quantity"]
            li["batch_number"] = batch.batch_number

    order = Order(
        order_code=gen_order_code(), user_id=u.id,
        full_name=p.address.full_name, email=u.email, phone=p.address.phone,
        line1=p.address.line1, line2=p.address.line2, city=p.address.city,
        state=p.address.state, pincode=p.address.pincode,
        subtotal_paise=totals["subtotal_paise"],
        bds_discount_paise=totals["bds_discount_paise"],
        upi_extra_discount_paise=totals["upi_extra_discount_paise"],
        shipping_paise=totals["shipping_paise"],
        total_paise=totals["total_paise"],
        advance_paid_paise=0,  # filled after payment success
        cod_remaining_paise=totals["cod_remaining_paise"],
        payment_method=p.payment_method, payment_status="pending",
        status="pending",
        estimated_delivery=datetime.utcnow() + timedelta(days=5),
    )
    db.add(order); db.flush()

    for li in totals["line_items"]:
        db.add(OrderItem(order_id=order.id, **li))

    # Payment record
    if p.payment_method == "upi":
        amount = totals["total_paise"]
        method = "upi"
    else:
        amount = totals["advance_paid_paise"]   # ₹110 advance
        method = "cod_advance"

    expires = datetime.utcnow() + timedelta(seconds=cfg.UPI_EXPIRY_SEC)
    upi_link = build_upi_link(amount, order.order_code)
    qr = qr_data_url(upi_link)

    pay = Payment(order_id=order.id, method=method, amount_paise=amount,
                  status="pending", upi_vpa=cfg.UPI_VPA,
                  qr_data_url=qr, qr_payload=upi_link, expires_at=expires)
    db.add(pay); db.commit(); db.refresh(order); db.refresh(pay)

    return {
        "order_id": order.id, "order_code": order.order_code,
        "payment_id": pay.id, "payment_method": p.payment_method,
        "amount_paise": amount,
        "total_paise": totals["total_paise"],
        "cod_remaining_paise": totals["cod_remaining_paise"],
        "advance_paid_paise": totals["advance_paid_paise"],
        "qr_data_url": qr, "upi_link": upi_link,
        "upi_vpa": cfg.UPI_VPA,
        "expires_at": expires.isoformat(),
        "expires_in_sec": cfg.UPI_EXPIRY_SEC,
        "sandbox_mode": cfg.PAYMENT_MODE == "sandbox",
    }

@app.get("/api/orders/my")
def my_orders(u: User = Depends(get_current_user), db: Session = Depends(get_db)):
    orders = db.query(Order).filter(Order.user_id == u.id).order_by(Order.created_at.desc()).all()
    out = []
    for o in orders:
        items = [{"product_name": it.product_name, "brand": it.brand, "size": it.size,
                  "flavour": it.flavour, "quantity": it.quantity,
                  "unit_price_paise": it.unit_price_paise} for it in o.items]
        out.append({
            "id": o.id, "order_code": o.order_code, "status": o.status,
            "payment_method": o.payment_method, "payment_status": o.payment_status,
            "total_paise": o.total_paise, "advance_paid_paise": o.advance_paid_paise,
            "cod_remaining_paise": o.cod_remaining_paise,
            "created_at": o.created_at.isoformat(),
            "estimated_delivery": o.estimated_delivery.isoformat() if o.estimated_delivery else None,
            "status_timestamps": json.loads(o.status_timestamps or "{}"),
            "items": items,
        })
    return out

@app.get("/api/orders/{oid}")
def order_detail(oid: int, u: User = Depends(get_current_user), db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == oid).first()
    if not o: raise HTTPException(404, "Order not found")
    if o.user_id != u.id and u.role != "admin":
        raise HTTPException(403, "Not allowed")
    pays = [{"id": p.id, "method": p.method, "amount_paise": p.amount_paise,
             "status": p.status, "transaction_ref": p.transaction_ref,
             "expires_at": p.expires_at.isoformat() if p.expires_at else None,
             "qr_data_url": p.qr_data_url if p.status == "pending" else "",
             "upi_link": p.qr_payload if p.status == "pending" else ""} for p in o.payments]
    items = [{"product_name": it.product_name, "brand": it.brand, "size": it.size,
              "flavour": it.flavour, "quantity": it.quantity,
              "unit_price_paise": it.unit_price_paise,
              "batch_number": it.batch_number} for it in o.items]
    return {
        "id": o.id, "order_code": o.order_code, "status": o.status,
        "payment_method": o.payment_method, "payment_status": o.payment_status,
        "subtotal_paise": o.subtotal_paise,
        "bds_discount_paise": o.bds_discount_paise,
        "upi_extra_discount_paise": o.upi_extra_discount_paise,
        "total_paise": o.total_paise,
        "advance_paid_paise": o.advance_paid_paise,
        "cod_remaining_paise": o.cod_remaining_paise,
        "full_name": o.full_name, "phone": o.phone,
        "line1": o.line1, "line2": o.line2, "city": o.city,
        "state": o.state, "pincode": o.pincode,
        "created_at": o.created_at.isoformat(),
        "estimated_delivery": o.estimated_delivery.isoformat() if o.estimated_delivery else None,
        "status_timestamps": json.loads(o.status_timestamps or "{}"),
        "items": items, "payments": pays,
    }

@app.post("/api/orders/{oid}/cancel")
def cancel_order(oid: int, u: User = Depends(get_current_user), db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == oid).first()
    if not o: raise HTTPException(404, "Not found")
    if o.user_id != u.id: raise HTTPException(403, "Not allowed")
    if o.status not in ("pending",):
        raise HTTPException(400, "Cannot cancel — order already in fulfilment")
    if o.payment_status == "paid":
        raise HTTPException(400, "Paid orders need admin intervention for refund")
    # restore stock
    for it in o.items:
        v = db.query(Variant).filter(Variant.id == it.variant_id).first()
        if v: v.stock += it.quantity
    o.status = "cancelled"
    db.commit()
    return {"ok": True}

# ---------- Payment status polling (server-side expiry) ----------
@app.get("/api/payments/{pay_id}/status")
def payment_status(pay_id: int, db: Session = Depends(get_db)):
    p = db.query(Payment).filter(Payment.id == pay_id).first()
    if not p: raise HTTPException(404, "Payment not found")
    # Server-side expiry
    if p.status == "pending" and p.expires_at and datetime.utcnow() > p.expires_at:
        p.status = "expired"
        db.commit()
    return {
        "id": p.id, "status": p.status, "amount_paise": p.amount_paise,
        "expires_at": p.expires_at.isoformat() if p.expires_at else None,
        "transaction_ref": p.transaction_ref,
        "sandbox_mode": cfg.PAYMENT_MODE == "sandbox",
    }

# ---------- Pincode serviceability (basic) ----------
@app.get("/api/pincode/{pin}")
def pincode_check(pin: str):
    if not pin.isdigit() or len(pin) != 6:
        raise HTTPException(400, "Invalid pincode")
    # real serviceability needs courier API; here we estimate by first digit
    eta_days = 2 + (int(pin[0]) % 5)
    return {"pincode": pin, "serviceable": True, "eta_days": eta_days,
            "cod_available": True, "message": f"Delivery in {eta_days}-{eta_days+2} days"}

# ---------- Support ----------
@app.post("/api/support")
def support_ticket(body: dict, db: Session = Depends(get_db)):
    # Minimal: log to AdminLog with admin_id=NULL
    log = AdminLog(admin_id=None, action="support_ticket",
                   meta=json.dumps(body, default=str))
    db.add(log); db.commit()
    return {"ok": True, "message": "Ticket received. We'll respond within 24h."}

# ============================================================
#                         ADMIN APIs
# ============================================================
def admin_log(db: Session, admin_id: int, action: str, meta: dict = None):
    db.add(AdminLog(admin_id=admin_id, action=action,
                    meta=json.dumps(meta or {}, default=str)))

@app.get("/api/admin/stats")
def admin_stats(a: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    total = db.query(Order).count()
    by_status = {}
    for s in ["pending", "order_confirmed", "shipping", "reached_city",
              "out_for_delivery", "delivered", "cancelled"]:
        by_status[s] = db.query(Order).filter(Order.status == s).count()
    revenue = db.query(Order).filter(Order.payment_status == "paid").all()
    total_rev = sum(o.total_paise for o in revenue)
    upi_orders = db.query(Order).filter(Order.payment_method == "upi").count()
    cod_orders = db.query(Order).filter(Order.payment_method == "cod").count()
    customers = db.query(User).filter(User.role == "customer").count()
    low_stock = db.query(Variant).filter(Variant.stock <= 5).count()
    return {
        "total_orders": total, "by_status": by_status,
        "revenue_paise": total_rev, "upi_orders": upi_orders,
        "cod_orders": cod_orders, "total_customers": customers,
        "low_stock_variants": low_stock,
    }

@app.post("/api/admin/products")
def admin_create_product(p: ProductIn, a: User = Depends(get_current_admin),
                         db: Session = Depends(get_db)):
    prod = Product(
        brand=p.brand, name=p.name, category=p.category,
        description=p.description, ingredients=p.ingredients,
        nutrition_json=p.nutrition_json, directions=p.directions,
        allergens=p.allergens, manufacturer=p.manufacturer,
        image_url=p.image_url, gallery_json=p.gallery_json,
        featured=p.featured, enabled=p.enabled,
    )
    db.add(prod); db.flush()
    for v in p.variants:
        sku = f"BDS-{prod.id}-{v.size}-{v.flavour}".replace(" ", "")[:40].upper()
        db.add(Variant(
            product_id=prod.id, sku=sku, size=v.size, flavour=v.flavour,
            mrp_paise=v.mrp_paise,
            price_paise=compute_bds_price(v.mrp_paise),
            stock=v.stock,
        ))
    admin_log(db, a.id, "create_product", {"id": prod.id})
    db.commit(); db.refresh(prod)
    return {"ok": True, "id": prod.id}

@app.put("/api/admin/products/{pid}")
def admin_update_product(pid: int, p: ProductIn, a: User = Depends(get_current_admin),
                         db: Session = Depends(get_db)):
    prod = db.query(Product).filter(Product.id == pid).first()
    if not prod: raise HTTPException(404, "Product not found")
    for f in ["brand","name","category","description","ingredients","nutrition_json",
              "directions","allergens","manufacturer","image_url","gallery_json"]:
        setattr(prod, f, getattr(p, f))
    prod.featured = p.featured
    prod.enabled = p.enabled
    db.flush()
    # simple variant replace strategy (cascade deletes batches — be careful in prod)
    existing_ids = {v.id for v in prod.variants}
    seen_ids = set()
    for v in p.variants:
        if getattr(v, "id", None) and v.id in existing_ids:
            ve = db.query(Variant).filter(Variant.id == v.id).first()
            ve.size = v.size; ve.flavour = v.flavour
            ve.mrp_paise = v.mrp_paise
            ve.price_paise = compute_bds_price(v.mrp_paise)
            ve.stock = v.stock
            seen_ids.add(v.id)
        else:
            sku = f"BDS-{prod.id}-{v.size}-{v.flavour}-{secrets.token_hex(2)}".replace(" ","")[:40].upper()
            nv = Variant(product_id=prod.id, sku=sku, size=v.size, flavour=v.flavour,
                         mrp_paise=v.mrp_paise, price_paise=compute_bds_price(v.mrp_paise),
                         stock=v.stock)
            db.add(nv); db.flush(); seen_ids.add(nv.id)
    admin_log(db, a.id, "update_product", {"id": pid})
    db.commit()
    return {"ok": True}

@app.delete("/api/admin/products/{pid}")
def admin_delete_product(pid: int, a: User = Depends(get_current_admin),
                         db: Session = Depends(get_db)):
    prod = db.query(Product).filter(Product.id == pid).first()
    if not prod: raise HTTPException(404, "Not found")
    db.delete(prod)
    admin_log(db, a.id, "delete_product", {"id": pid})
    db.commit()
    return {"ok": True}

@app.post("/api/admin/variants/{vid}/batches")
def admin_add_batch(vid: int, b: BatchIn, a: User = Depends(get_current_admin),
                    db: Session = Depends(get_db)):
    v = db.query(Variant).filter(Variant.id == vid).first()
    if not v: raise HTTPException(404, "Variant not found")
    try:
        exp = datetime.fromisoformat(b.expiry_date)
        mfg = datetime.fromisoformat(b.manufacturing_date) if b.manufacturing_date else None
    except Exception:
        raise HTTPException(400, "Invalid dates (use ISO YYYY-MM-DD)")
    bt = Batch(variant_id=vid, batch_number=b.batch_number,
               manufacturing_date=mfg, expiry_date=exp, quantity=b.quantity)
    db.add(bt)
    v.stock += b.quantity
    admin_log(db, a.id, "add_batch", {"variant_id": vid, "batch": b.batch_number})
    db.commit()
    return {"ok": True, "id": bt.id}

@app.get("/api/admin/orders")
def admin_orders(a: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    orders = db.query(Order).order_by(Order.created_at.desc()).all()
    out = []
    for o in orders:
        u = db.query(User).filter(User.id == o.user_id).first()
        out.append({
            "id": o.id, "order_code": o.order_code,
            "customer_name": o.full_name or (u.full_name if u else ""),
            "customer_email": u.email if u else "",
            "phone": o.phone, "city": o.city, "pincode": o.pincode,
            "total_paise": o.total_paise, "advance_paid_paise": o.advance_paid_paise,
            "cod_remaining_paise": o.cod_remaining_paise,
            "payment_method": o.payment_method, "payment_status": o.payment_status,
            "status": o.status, "created_at": o.created_at.isoformat(),
            "estimated_delivery": o.estimated_delivery.isoformat() if o.estimated_delivery else None,
        })
    return out

@app.get("/api/admin/orders/{oid}")
def admin_order_detail(oid: int, a: User = Depends(get_current_admin),
                       db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == oid).first()
    if not o: raise HTTPException(404, "Not found")
    items = [{"product_name": it.product_name, "brand": it.brand, "size": it.size,
              "flavour": it.flavour, "quantity": it.quantity,
              "unit_price_paise": it.unit_price_paise, "batch_number": it.batch_number}
             for it in o.items]
    pays = [{"id": p.id, "method": p.method, "amount_paise": p.amount_paise,
             "status": p.status, "transaction_ref": p.transaction_ref,
             "qr_data_url": p.qr_data_url, "expires_at": p.expires_at.isoformat() if p.expires_at else None}
            for p in o.payments]
    return {
        "id": o.id, "order_code": o.order_code,
        "full_name": o.full_name, "email": o.email, "phone": o.phone,
        "line1": o.line1, "line2": o.line2, "city": o.city,
        "state": o.state, "pincode": o.pincode,
        "subtotal_paise": o.subtotal_paise,
        "bds_discount_paise": o.bds_discount_paise,
        "upi_extra_discount_paise": o.upi_extra_discount_paise,
        "total_paise": o.total_paise,
        "advance_paid_paise": o.advance_paid_paise,
        "cod_remaining_paise": o.cod_remaining_paise,
        "payment_method": o.payment_method, "payment_status": o.payment_status,
        "status": o.status,
        "status_timestamps": json.loads(o.status_timestamps or "{}"),
        "estimated_delivery": o.estimated_delivery.isoformat() if o.estimated_delivery else None,
        "created_at": o.created_at.isoformat(),
        "items": items, "payments": pays,
    }

@app.post("/api/admin/payments/verify")
def admin_verify_payment(p: PaymentVerifyIn, a: User = Depends(get_current_admin),
                         db: Session = Depends(get_db)):
    pay = db.query(Payment).filter(Payment.id == p.payment_id).first()
    if not pay: raise HTTPException(404, "Payment not found")
    if pay.status == "success":
        return {"ok": True, "already": True}
    if pay.status == "expired":
        raise HTTPException(400, "QR already expired")
    pay.status = "success"
    pay.transaction_ref = p.transaction_ref
    pay.verified_at = datetime.utcnow()
    o = db.query(Order).filter(Order.id == pay.order_id).first()
    if o:
        if pay.method == "upi":
            o.payment_status = "paid"
            o.advance_paid_paise = o.total_paise
            o.status = "order_confirmed"
            ts = json.loads(o.status_timestamps or "{}")
            ts["order_confirmed"] = datetime.utcnow().isoformat()
            o.status_timestamps = json.dumps(ts)
        elif pay.method == "cod_advance":
            o.advance_paid_paise = pay.amount_paise
            o.status = "order_confirmed"
            ts = json.loads(o.status_timestamps or "{}")
            ts["order_confirmed"] = datetime.utcnow().isoformat()
            o.status_timestamps = json.dumps(ts)
            # COD remaining is paid on delivery — payment_status stays pending until then
            o.payment_status = "cod_advance_paid"
    admin_log(db, a.id, "verify_payment", {"payment_id": pay.id, "ref": p.transaction_ref})
    db.commit()
    return {"ok": True}

@app.post("/api/admin/orders/{oid}/status")
def admin_set_status(oid: int, s: StatusUpdateIn, a: User = Depends(get_current_admin),
                     db: Session = Depends(get_db)):
    o = db.query(Order).filter(Order.id == oid).first()
    if not o: raise HTTPException(404, "Not found")
    allowed = ["pending", "order_confirmed", "shipping", "reached_city",
               "out_for_delivery", "delivered", "cancelled"]
    if s.status not in allowed:
        raise HTTPException(400, "Invalid status")
    o.status = s.status
    ts = json.loads(o.status_timestamps or "{}")
    ts[s.status] = datetime.utcnow().isoformat()
    o.status_timestamps = json.dumps(ts)
    if s.estimated_delivery:
        try:
            o.estimated_delivery = datetime.fromisoformat(s.estimated_delivery)
        except Exception:
            pass
    if s.status == "delivered":
        # COD — collect remaining at delivery
        if o.payment_method == "cod":
            o.payment_status = "paid"
            o.advance_paid_paise = o.total_paise
    admin_log(db, a.id, "set_status", {"order_id": oid, "status": s.status})
    db.commit()
    return {"ok": True}

@app.get("/api/admin/products")
def admin_list_products(a: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    prods = db.query(Product).order_by(Product.id.desc()).all()
    out = []
    for p in prods:
        variants = [{"id": v.id, "sku": v.sku, "size": v.size, "flavour": v.flavour,
                     "mrp_paise": v.mrp_paise, "price_paise": v.price_paise,
                     "stock": v.stock, "enabled": v.enabled}
                    for v in p.variants]
        out.append({"id": p.id, "brand": p.brand, "name": p.name,
                    "category": p.category, "enabled": p.enabled,
                    "featured": p.featured, "image_url": p.image_url,
                    "variants": variants})
    return out

@app.get("/api/admin/low-stock")
def admin_low_stock(a: User = Depends(get_current_admin), db: Session = Depends(get_db)):
    vs = db.query(Variant).filter(Variant.stock <= 5).all()
    out = []
    for v in vs:
        p = v.product
        out.append({"variant_id": v.id, "product": f"{p.brand} {p.name}",
                    "size": v.size, "flavour": v.flavour, "stock": v.stock})
    return out

@app.post("/api/admin/change-password")
def admin_change_password(body: dict, a: User = Depends(get_current_admin),
                          db: Session = Depends(get_db)):
    old = body.get("old_password", "")
    new = body.get("new_password", "")
    if not verify_pw(old, a.password_hash):
        raise HTTPException(400, "Old password incorrect")
    if len(new) < 6:
        raise HTTPException(400, "New password too short")
    a.password_hash = hash_pw(new)
    admin_log(db, a.id, "change_password", {})
    db.commit()
    return {"ok": True}

# ============================================================
#                     BOOTSTRAP + SEED
# ============================================================
def seed_demo_products(db: Session):
    if db.query(Product).count() > 0:
        return
    # ⚠️ Real brands; MRP values are placeholders — admin MUST verify & set real MRP.
    # Batch / expiry intentionally left empty — admin adds via inventory panel.
    demo = [
        {"brand": "MuscleBlaze", "name": "Biozyme Performance Whey",
         "category": "whey", "mrp": 3499,
         "desc": "Biozyme Whey Protein with digestive enzymes for better absorption.",
         "size": "1kg", "flavour": "Chocolate", "featured": True},
        {"brand": "Optimum Nutrition", "name": "Gold Standard 100% Whey",
         "category": "whey", "mrp": 4299,
         "desc": "World's best-selling whey protein. 24g protein per serving.",
         "size": "1kg", "flavour": "Double Rich Chocolate", "featured": True},
        {"brand": "Nakpro", "name": "Whey Protein Concentrate",
         "category": "whey", "mrp": 2599,
         "desc": "Raw whey protein concentrate. Lab tested, no added sugar.",
         "size": "1kg", "flavour": "Unflavoured", "featured": False},
        {"brand": "MyProtein", "name": "Impact Whey Protein",
         "category": "whey", "mrp": 3199,
         "desc": "Premium whey protein with 21g protein per serving.",
         "size": "1kg", "flavour": "Vanilla", "featured": False},
        {"brand": "GNC", "name": "Pro Performance Creatine Monohydrate",
         "category": "creatine", "mrp": 1299,
         "desc": "Pure creatine monohydrate — 3g per serving, unflavoured.",
         "size": "250g", "flavour": "Unflavoured", "featured": True},
        {"brand": "AS-IT-IS", "name": "Creatine Monohydrate",
         "category": "creatine", "mrp": 899,
         "desc": "Micronised creatine monohydrate. 100% pure.",
         "size": "250g", "flavour": "Unflavoured", "featured": False},
        {"brand": "MyFitness", "name": "Mass Gainer Chocolate",
         "category": "gainer", "mrp": 2999,
         "desc": "High calorie mass gainer with complex carbs.",
         "size": "3kg", "flavour": "Chocolate", "featured": False},
        {"brand": "MuscleBlaze", "name": "Pre-Workout WrathX",
         "category": "preworkout", "mrp": 1999,
         "desc": "Explosive pre-workout with caffeine, beta-alanine.",
         "size": "300g", "flavour": "Fruit Punch", "featured": False},
    ]
    for d in demo:
        p = Product(
            brand=d["brand"], name=d["name"], category=d["category"],
            description=d["desc"],
            ingredients="(Admin to fill — verify from official packaging)",
            nutrition_json="{}",
            directions="(Admin to fill)",
            allergens="(Admin to fill)",
            manufacturer=d["brand"] + " (verified manufacturing partner)",
            featured=d["featured"], enabled=True,
        )
        db.add(p); db.flush()
        v = Variant(
            product_id=p.id,
            sku=f"BDS-{p.id}-{d['size']}-{d['flavour']}".replace(" ","")[:40].upper(),
            size=d["size"], flavour=d["flavour"],
            mrp_paise=d["mrp"] * 100,
            price_paise=compute_bds_price(d["mrp"] * 100),
            stock=0,  # ⚠️ admin must add stock + batch via inventory
        )
        db.add(v)
    db.commit()
    print("[BDS] Demo products seeded — admin must set real MRP, stock, batch & expiry.")

@app.on_event("startup")
def bootstrap():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.email == cfg.ADMIN_EMAIL).first()
        if not admin:
            admin = User(full_name="BDS Admin", email=cfg.ADMIN_EMAIL,
                         password_hash=hash_pw(cfg.ADMIN_INITIAL_PASSWORD),
                         role="admin")
            db.add(admin); db.commit()
            print(f"[BDS] Admin created: {cfg.ADMIN_EMAIL}")
        seed_demo_products(db)
    finally:
        db.close()

# ---------- Serve frontend ----------
ROOT = Path(__file__).resolve().parent
INDEX = ROOT / "index.html"

@app.get("/")
def serve_index():
    if INDEX.exists():
        return FileResponse(INDEX)
    return JSONResponse({"message": "index.html not found"})

# Catch-all for SPA hash routes (not needed for hash but safe)
@app.get("/{full_path:path}")
def spa_catchall(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "Not found")
    if INDEX.exists():
        return FileResponse(INDEX)
    raise HTTPException(404, "Not found")
