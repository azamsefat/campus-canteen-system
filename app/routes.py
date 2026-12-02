from flask import request, session
from flask_restx import Resource, fields, Namespace
from werkzeug.security import check_password_hash, generate_password_hash

from app.repositories import ProductRepository, StudentRepository, OrderRepository
from app.services import CartService, CheckoutService


def register_routes(api, db):
    ns = Namespace("api", description="Canteen operations")

    # Add columns required by the frontend without deleting existing data.
    with db.connect() as con:
        existing = {
            row["name"] for row in con.execute("PRAGMA table_info(products)")
        }

        migrations = {
            "description": "TEXT DEFAULT ''",
            "category": "TEXT DEFAULT 'Popular'",
            "image_url": "TEXT DEFAULT ''",
        }

        for column, definition in migrations.items():
            if column not in existing:
                con.execute(
                    f"ALTER TABLE products ADD COLUMN {column} {definition}"
                )

    product_model = api.model("Product", {
        "id": fields.Integer,
        "name": fields.String,
        "description": fields.String,
        "category": fields.String,
        "image_url": fields.String,
        "price": fields.Float,
        "stock": fields.Integer,
    })

    auth_input = api.model("AuthInput", {
        "name": fields.String,
        "email": fields.String(required=True),
        "password": fields.String(required=True),
    })

    cart_input = api.model("CartInput", {
        "student_id": fields.Integer(required=True),
        "item_id": fields.Integer(required=True),
        "quantity": fields.Integer(required=True),
    })

    cart_remove = api.model("CartRemove", {
        "student_id": fields.Integer(required=True),
        "item_id": fields.Integer(required=True),
    })

    product_input = api.model("ProductInput", {
        "name": fields.String(required=True),
        "description": fields.String,
        "category": fields.String,
        "image_url": fields.String,
        "price": fields.Float(required=True),
        "stock": fields.Integer(required=True),
    })

    def public_user(row):
        if row is None:
            return None

        return {
            "id": row["id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
            "student_id": row["student_id"],
        }

    def require_admin():
        user_id = session.get("user_id")

        if not user_id:
            return None, ({"message": "Please login first."}, 401)

        with db.connect() as con:
            user = con.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()

        if user is None or user["role"] != "admin":
            return None, ({"message": "Admin access required."}, 403)

        return user, None

    # ---------------- AUTH ----------------

    @ns.route("/auth/register")
    class Register(Resource):
        @ns.expect(auth_input, validate=True)
        def post(self):
            data = request.get_json() or {}

            name = (data.get("name") or "").strip()
            email = (data.get("email") or "").strip().lower()
            password = data.get("password") or ""

            if not name:
                return {"message": "Full name is required."}, 400

            if not email or "@" not in email:
                return {"message": "Enter a valid email address."}, 400

            if len(password) < 8:
                return {"message": "Password must be at least 8 characters."}, 400

            try:
                with db.connect() as con:
                    cursor = con.execute(
                        "INSERT INTO students(name, card_balance) VALUES (?, ?)",
                        (name, 500.0),
                    )
                    student_id = cursor.lastrowid

                    cursor = con.execute(
                        """
                        INSERT INTO users
                        (name, email, password_hash, role, student_id)
                        VALUES (?, ?, ?, 'student', ?)
                        """,
                        (
                            name,
                            email,
                            generate_password_hash(password),
                            student_id,
                        ),
                    )

                    row = con.execute(
                        "SELECT * FROM users WHERE id = ?",
                        (cursor.lastrowid,),
                    ).fetchone()

            except Exception as exc:
                if "UNIQUE" in str(exc).upper():
                    return {
                        "message": "An account with this email already exists."
                    }, 409
                raise

            session["user_id"] = row["id"]
            return {"user": public_user(row)}, 201

    @ns.route("/auth/login")
    class Login(Resource):
        @ns.expect(auth_input, validate=True)
        def post(self):
            data = request.get_json() or {}

            email = (data.get("email") or "").strip().lower()
            password = data.get("password") or ""

            with db.connect() as con:
                row = con.execute(
                    "SELECT * FROM users WHERE email = ? COLLATE NOCASE",
                    (email,),
                ).fetchone()

            if row is None or not check_password_hash(
                row["password_hash"], password
            ):
                return {"message": "Incorrect email or password."}, 401

            session["user_id"] = row["id"]
            return {"user": public_user(row)}, 200

    @ns.route("/auth/me")
    class CurrentUser(Resource):
        def get(self):
            user_id = session.get("user_id")

            if not user_id:
                return {"user": None}, 200

            with db.connect() as con:
                row = con.execute(
                    "SELECT * FROM users WHERE id = ?", (user_id,)
                ).fetchone()

            if row is None:
                session.clear()
                return {"user": None}, 200

            return {"user": public_user(row)}, 200

        def delete(self):
            session.clear()
            return {"message": "Signed out successfully."}, 200

    # ---------------- MENU ----------------

    @ns.route("/menu")
    class Menu(Resource):
        @ns.marshal_list_with(product_model)
        def get(self):
            with db.connect() as con:
                rows = con.execute(
                    """
                    SELECT id, name, description, category,
                           image_url, price, stock
                    FROM products
                    ORDER BY id DESC
                    """
                ).fetchall()

            return [dict(row) for row in rows]

    # ---------------- STUDENTS ----------------

    @ns.route("/students/<int:student_id>")
    class Student(Resource):
        def get(self, student_id):
            student = StudentRepository(db).get(student_id)
            return (
                student or {"message": "Student not found."},
                200 if student else 404,
            )

    # ---------------- CART ----------------

    @ns.route("/cart")
    class CartAdd(Resource):
        @ns.expect(cart_input, validate=True)
        def post(self):
            data = request.get_json() or {}

            try:
                result = CartService(db).add_item(
                    data["student_id"],
                    data["item_id"],
                    data["quantity"],
                )
                return result, 200
            except ValueError as exc:
                return {"message": str(exc)}, 400

    @ns.route("/cart/<int:student_id>")
    class CartView(Resource):
        def get(self, student_id):
            return CartService(db).get_cart(student_id)

    @ns.route("/cart/remove")
    class CartRemove(Resource):
        @ns.expect(cart_remove, validate=True)
        def post(self):
            data = request.get_json() or {}

            return CartService(db).remove_item(
                data["student_id"],
                data["item_id"],
            )

    # ---------------- CHECKOUT ----------------

    @ns.route("/checkout/<int:student_id>")
    class Checkout(Resource):
        def post(self, student_id):
            try:
                return CheckoutService(db).checkout(student_id), 201
            except ValueError as exc:
                return {"message": str(exc)}, 400

    # ---------------- STUDENT ORDERS ----------------

    @ns.route("/orders/<int:student_id>")
    class Orders(Resource):
        def get(self, student_id):
            return OrderRepository(db).history(student_id)

    # ---------------- ADMIN OVERVIEW ----------------

    @ns.route("/admin/overview")
    class AdminOverview(Resource):
        def get(self):
            _, error = require_admin()
            if error:
                return error

            with db.connect() as con:
                products = con.execute(
                    "SELECT COUNT(*) AS total FROM products"
                ).fetchone()["total"]

                orders = con.execute(
                    "SELECT COUNT(*) AS total FROM orders"
                ).fetchone()["total"]

                students = con.execute(
                    "SELECT COUNT(*) AS total FROM students"
                ).fetchone()["total"]

                revenue = con.execute(
                    "SELECT COALESCE(SUM(total), 0) AS total FROM orders "
                    "WHERE status != 'CANCELLED'"
                ).fetchone()["total"]

            return {
                "products": products,
                "orders": orders,
                "students": students,
                "revenue": revenue,
            }

    # ---------------- ADMIN STUDENTS ----------------

    @ns.route("/admin/students")
    class AdminStudents(Resource):
        def get(self):
            _, error = require_admin()
            if error:
                return error

            with db.connect() as con:
                rows = con.execute(
                    """
                    SELECT s.id, s.name, s.card_balance, u.email
                    FROM students s
                    LEFT JOIN users u ON u.student_id = s.id
                    ORDER BY s.id DESC
                    """
                ).fetchall()

            return [dict(row) for row in rows]

    # ---------------- ADMIN ORDERS ----------------

    @ns.route("/admin/orders")
    class AdminOrders(Resource):
        def get(self):
            _, error = require_admin()
            if error:
                return error

            with db.connect() as con:
                rows = con.execute(
                    """
                    SELECT o.id, o.student_id, o.subtotal, o.discount,
                           o.total, o.status, s.name AS student_name
                    FROM orders o
                    JOIN students s ON s.id = o.student_id
                    ORDER BY o.id DESC
                    """
                ).fetchall()

            return [dict(row) for row in rows]

    @ns.route("/admin/orders/<int:order_id>/status")
    class AdminOrderStatus(Resource):
        def patch(self, order_id):
            _, error = require_admin()
            if error:
                return error

            data = request.get_json() or {}
            status = (data.get("status") or "").upper()

            allowed = {
                "PAID", "PREPARING", "READY",
                "COMPLETED", "CANCELLED",
            }

            if status not in allowed:
                return {"message": "Invalid order status."}, 400

            with db.connect() as con:
                cursor = con.execute(
                    "UPDATE orders SET status = ? WHERE id = ?",
                    (status, order_id),
                )

                if cursor.rowcount == 0:
                    return {"message": "Order not found."}, 404

            return {"message": "Order status updated."}, 200

    # ---------------- ADMIN PRODUCTS ----------------

    @ns.route("/admin/products")
    class AdminProducts(Resource):
        @ns.expect(product_input, validate=True)
        def post(self):
            _, error = require_admin()
            if error:
                return error

            data = request.get_json() or {}

            name = (data.get("name") or "").strip()
            description = data.get("description") or ""
            category = data.get("category") or "Popular"
            image_url = data.get("image_url") or ""

            try:
                price = float(data.get("price"))
                stock = int(data.get("stock"))
            except (ValueError, TypeError):
                return {"message": "Invalid price or stock."}, 400

            if not name or price < 0 or stock < 0:
                return {"message": "Invalid product information."}, 400

            with db.connect() as con:
                cursor = con.execute(
                    """
                    INSERT INTO products
                    (name, description, category, image_url, price, stock)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (name, description, category, image_url, price, stock),
                )

                row = con.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (cursor.lastrowid,),
                ).fetchone()

            return dict(row), 201

    @ns.route("/admin/products/<int:product_id>")
    class AdminProduct(Resource):
        @ns.expect(product_input, validate=True)
        def put(self, product_id):
            _, error = require_admin()
            if error:
                return error

            data = request.get_json() or {}

            name = (data.get("name") or "").strip()

            try:
                price = float(data.get("price"))
                stock = int(data.get("stock"))
            except (ValueError, TypeError):
                return {"message": "Invalid price or stock."}, 400

            if not name or price < 0 or stock < 0:
                return {"message": "Invalid product information."}, 400

            with db.connect() as con:
                cursor = con.execute(
                    """
                    UPDATE products
                    SET name = ?, description = ?, category = ?,
                        image_url = ?, price = ?, stock = ?
                    WHERE id = ?
                    """,
                    (
                        name,
                        data.get("description") or "",
                        data.get("category") or "Popular",
                        data.get("image_url") or "",
                        price,
                        stock,
                        product_id,
                    ),
                )

                if cursor.rowcount == 0:
                    return {"message": "Product not found."}, 404

                row = con.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()

            return dict(row), 200

        def delete(self, product_id):
            _, error = require_admin()
            if error:
                return error

            with db.connect() as con:
                product = con.execute(
                    "SELECT id FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()

                if product is None:
                    return {"message": "Product not found."}, 404

                used = con.execute(
                    "SELECT COUNT(*) AS total FROM order_items "
                    "WHERE product_name = (SELECT name FROM products WHERE id = ?)",
                    (product_id,),
                ).fetchone()["total"]

                if used:
                    return {
                        "message": "This product is part of an order and cannot be deleted."
                    }, 400

                con.execute(
                    "DELETE FROM cart_items WHERE product_id = ?",
                    (product_id,),
                )
                con.execute(
                    "DELETE FROM products WHERE id = ?",
                    (product_id,),
                )

            return {"message": "Product deleted successfully."}, 200

    # ---------------- ADMIN RESTOCK ----------------

    @ns.route("/admin/products/<int:product_id>/restock")
    class AdminRestock(Resource):
        def post(self, product_id):
            _, error = require_admin()
            if error:
                return error

            data = request.get_json() or {}

            try:
                amount = int(data.get("amount", 0))
            except (ValueError, TypeError):
                return {"message": "Invalid restock quantity."}, 400

            if amount <= 0:
                return {
                    "message": "Quantity must be greater than zero."
                }, 400

            with db.connect() as con:
                product = con.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()

                if product is None:
                    return {"message": "Product not found."}, 404

                con.execute(
                    "UPDATE products SET stock = stock + ? WHERE id = ?",
                    (amount, product_id),
                )

                updated = con.execute(
                    "SELECT * FROM products WHERE id = ?",
                    (product_id,),
                ).fetchone()

            return {
                "message": "Stock restocked successfully.",
                "product": dict(updated),
            }, 200

    api.add_namespace(ns)