import os
from datetime import date, timedelta
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import (
    JWTManager, create_access_token, get_jwt, get_jwt_identity,
    jwt_required
)
from sqlalchemy import or_, func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()
db = SQLAlchemy()
jwt = JWTManager()

def create_app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-only-change-me")
    app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY", "dev-jwt-only-change-me")
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv(
        "DATABASE_URL",
        "mysql+pymysql://root:password@localhost:3306/library_db?charset=utf8mb4"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["LOAN_PERIOD_DAYS"] = int(os.getenv("LOAN_PERIOD_DAYS", "14"))
    app.config["MAX_ACTIVE_LOANS"] = int(os.getenv("MAX_ACTIVE_LOANS", "3"))
    db.init_app(app)
    jwt.init_app(app)

    @app.get("/")
    def home():
        return jsonify({
            "message": "Library Book Management System API",
            "docs": "See API_DOCUMENTATION.md",
            "health": "/api/health"
        })

    @app.get("/api/health")
    def health():
        try:
            db.session.execute(db.text("SELECT 1"))
            return jsonify({"status": "ok", "database": "connected"})
        except Exception:
            db.session.rollback()
            return jsonify({"status": "error", "database": "unavailable"}), 503

    @app.cli.command("init-db")
    def init_db():
        """Create all database tables."""
        with app.app_context():
            db.create_all()
        print("Database tables created.")

    @app.cli.command("create-admin")
    def create_admin():
        """Create the first administrator from environment variables."""
        import click
        username = os.getenv("ADMIN_USERNAME")
        password = os.getenv("ADMIN_PASSWORD")
        if not username or not password:
            raise click.ClickException("Set ADMIN_USERNAME and ADMIN_PASSWORD in .env first.")
        if User.query.filter_by(username=username).first():
            raise click.ClickException("That username already exists.")
        user = User(username=username, password_hash=generate_password_hash(password),
                    role="admin", status="active")
        db.session.add(user)
        db.session.commit()
        print(f"Administrator '{username}' created.")

    def error(message, status=400):
        return jsonify({"error": message}), status

    def role_required(*roles):
        def decorator(fn):
            @wraps(fn)
            @jwt_required()
            def wrapper(*args, **kwargs):
                claims = get_jwt()
                if claims.get("role") not in roles:
                    return error("You do not have permission to perform this action.", 403)
                return fn(*args, **kwargs)
            return wrapper
        return decorator

    def payload():
        return request.get_json(silent=True) or {}

    def positive_int(value, field):
        try:
            number = int(value)
            if number <= 0:
                raise ValueError
            return number
        except (TypeError, ValueError):
            raise ValueError(f"{field} must be a positive integer.")

    # ----------------------------- Database models -----------------------------
    class User(db.Model):
        __tablename__ = "users"
        user_id = db.Column(db.Integer, primary_key=True)
        username = db.Column(db.String(80), unique=True, nullable=False)
        password_hash = db.Column(db.String(255), nullable=False)
        role = db.Column(db.Enum("admin", "librarian", "member"), nullable=False)
        status = db.Column(db.Enum("active", "inactive"), nullable=False, default="active")

    class Member(db.Model):
        __tablename__ = "members"
        member_id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), unique=True)
        full_name = db.Column(db.String(120), nullable=False)
        email = db.Column(db.String(120), unique=True, nullable=False)
        phone = db.Column(db.String(20))
        member_status = db.Column(db.Enum("active", "inactive"), nullable=False, default="active")

    class Librarian(db.Model):
        __tablename__ = "librarians"
        librarian_id = db.Column(db.Integer, primary_key=True)
        user_id = db.Column(db.Integer, db.ForeignKey("users.user_id"), unique=True, nullable=False)
        full_name = db.Column(db.String(120), nullable=False)
        staff_code = db.Column(db.String(40), unique=True, nullable=False)

    class Book(db.Model):
        __tablename__ = "books"
        book_id = db.Column(db.Integer, primary_key=True)
        isbn = db.Column(db.String(20), unique=True)
        title = db.Column(db.String(200), nullable=False, index=True)
        author = db.Column(db.String(120), nullable=False, index=True)
        category = db.Column(db.String(80), nullable=False, index=True)
        publisher = db.Column(db.String(120))
        status = db.Column(db.Enum("active", "inactive"), nullable=False, default="active")

    class BookCopy(db.Model):
        __tablename__ = "book_copies"
        copy_id = db.Column(db.Integer, primary_key=True)
        book_id = db.Column(db.Integer, db.ForeignKey("books.book_id"), nullable=False, index=True)
        accession_no = db.Column(db.String(40), unique=True, nullable=False)
        copy_status = db.Column(db.Enum("available", "issued", "inactive"), nullable=False, default="available")

    class Loan(db.Model):
        __tablename__ = "loans"
        loan_id = db.Column(db.Integer, primary_key=True)
        copy_id = db.Column(db.Integer, db.ForeignKey("book_copies.copy_id"), nullable=False, index=True)
        member_id = db.Column(db.Integer, db.ForeignKey("members.member_id"), nullable=False, index=True)
        librarian_id = db.Column(db.Integer, db.ForeignKey("librarians.librarian_id"), nullable=False)
        issue_date = db.Column(db.Date, nullable=False, default=date.today)
        due_date = db.Column(db.Date, nullable=False)
        return_date = db.Column(db.Date)
        status = db.Column(db.Enum("active", "returned"), nullable=False, default="active")

    def book_json(book):
        copies = BookCopy.query.filter_by(book_id=book.book_id)
        return {
            "book_id": book.book_id, "isbn": book.isbn, "title": book.title,
            "author": book.author, "category": book.category, "publisher": book.publisher,
            "status": book.status,
            "total_copies": copies.filter(BookCopy.copy_status != "inactive").count(),
            "available_copies": copies.filter_by(copy_status="available").count()
        }

    def loan_json(loan):
        copy = db.session.get(BookCopy, loan.copy_id)
        book = db.session.get(Book, copy.book_id) if copy else None
        member = db.session.get(Member, loan.member_id)
        return {
            "loan_id": loan.loan_id, "copy_id": loan.copy_id,
            "accession_no": copy.accession_no if copy else None,
            "book_id": book.book_id if book else None,
            "book_title": book.title if book else None,
            "member_id": loan.member_id, "member_name": member.full_name if member else None,
            "librarian_id": loan.librarian_id,
            "issue_date": loan.issue_date.isoformat(), "due_date": loan.due_date.isoformat(),
            "return_date": loan.return_date.isoformat() if loan.return_date else None,
            "status": loan.status,
            "overdue": loan.status == "active" and loan.due_date < date.today()
        }

    # -------------------------------- Authentication ---------------------------
    @app.post("/api/auth/register")
    def register():
        """Public self-registration creates a member account only."""
        data = payload()
        required = ["username", "password", "full_name", "email"]
        if any(not data.get(k) for k in required):
            return error("username, password, full_name and email are required.")
        if len(data["password"]) < 8:
            return error("Password must contain at least 8 characters.")
        user = User(username=data["username"].strip(),
                    password_hash=generate_password_hash(data["password"]),
                    role="member", status="active")
        db.session.add(user)
        try:
            db.session.flush()
            member = Member(user_id=user.user_id, full_name=data["full_name"].strip(),
                            email=data["email"].strip().lower(), phone=data.get("phone"))
            db.session.add(member)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return error("Username or email is already registered.", 409)
        return jsonify({"message": "Member registered.", "member_id": member.member_id}), 201

    @app.post("/api/auth/login")
    def login():
        data = payload()
        user = User.query.filter_by(username=data.get("username", "")).first()
        if not user or user.status != "active" or not check_password_hash(
                user.password_hash, data.get("password", "")):
            return error("Invalid username or password.", 401)
        token = create_access_token(identity=str(user.user_id),
                                    additional_claims={"role": user.role})
        return jsonify({"access_token": token, "token_type": "Bearer",
                        "user": {"user_id": user.user_id, "username": user.username,
                                 "role": user.role}})

    # --------------------------------- Books -----------------------------------
    @app.get("/api/books")
    def list_books():
        term = request.args.get("q", "").strip()
        query = Book.query.filter_by(status="active")
        if term:
            like = f"%{term}%"
            query = query.filter(or_(Book.title.ilike(like), Book.author.ilike(like),
                                     Book.isbn.ilike(like), Book.category.ilike(like)))
        return jsonify([book_json(b) for b in query.order_by(Book.title).all()])

    @app.get("/api/books/<int:book_id>")
    def get_book(book_id):
        book = db.session.get(Book, book_id)
        if not book:
            return error("Book not found.", 404)
        return jsonify(book_json(book))

    @app.post("/api/books")
    @role_required("admin", "librarian")
    def add_book():
        data = payload()
        if not all(data.get(k) for k in ("title", "author", "category")):
            return error("title, author and category are required.")
        try:
            count = positive_int(data.get("copies", 1), "copies")
            book = Book(isbn=data.get("isbn"), title=data["title"].strip(),
                        author=data["author"].strip(), category=data["category"].strip(),
                        publisher=data.get("publisher"))
            db.session.add(book)
            db.session.flush()
            for i in range(count):
                accession = f"BK{book.book_id:05d}-{i+1:03d}"
                db.session.add(BookCopy(book_id=book.book_id, accession_no=accession))
            db.session.commit()
            return jsonify(book_json(book)), 201
        except ValueError as exc:
            db.session.rollback()
            return error(str(exc))
        except IntegrityError:
            db.session.rollback()
            return error("ISBN already exists or book data conflicts with an existing record.", 409)

    @app.put("/api/books/<int:book_id>")
    @role_required("admin", "librarian")
    def update_book(book_id):
        book = db.session.get(Book, book_id)
        if not book:
            return error("Book not found.", 404)
        data = payload()
        for field in ("isbn", "title", "author", "category", "publisher", "status"):
            if field in data:
                setattr(book, field, data[field])
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return error("ISBN already belongs to another book.", 409)
        return jsonify(book_json(book))

    # -------------------------------- Members ----------------------------------
    @app.get("/api/members")
    @role_required("admin", "librarian")
    def list_members():
        return jsonify([{"member_id": m.member_id, "full_name": m.full_name,
                         "email": m.email, "phone": m.phone,
                         "member_status": m.member_status}
                        for m in Member.query.order_by(Member.full_name).all()])

    @app.post("/api/members")
    @role_required("admin", "librarian")
    def add_member():
        data = payload()
        if not all(data.get(k) for k in ("username", "password", "full_name", "email")):
            return error("username, password, full_name and email are required.")
        if len(data["password"]) < 8:
            return error("Password must contain at least 8 characters.")
        user = User(username=data["username"], password_hash=generate_password_hash(data["password"]),
                    role="member", status="active")
        db.session.add(user)
        try:
            db.session.flush()
            member = Member(user_id=user.user_id, full_name=data["full_name"],
                            email=data["email"].lower(), phone=data.get("phone"))
            db.session.add(member)
            db.session.commit()
            return jsonify({"member_id": member.member_id, "full_name": member.full_name}), 201
        except IntegrityError:
            db.session.rollback()
            return error("Username or email already exists.", 409)

    @app.patch("/api/members/<int:member_id>")
    @role_required("admin", "librarian")
    def update_member(member_id):
        member = db.session.get(Member, member_id)
        if not member:
            return error("Member not found.", 404)
        data = payload()
        for field in ("full_name", "email", "phone", "member_status"):
            if field in data:
                setattr(member, field, data[field])
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return error("Email already belongs to another member.", 409)
        return jsonify({"member_id": member.member_id, "full_name": member.full_name,
                        "email": member.email, "phone": member.phone,
                        "member_status": member.member_status})

    # ------------------------------ Circulation -------------------------------
    @app.post("/api/loans")
    @role_required("admin", "librarian")
    def issue_book():
        data = payload()
        try:
            member_id = positive_int(data.get("member_id"), "member_id")
            copy_id = positive_int(data.get("copy_id"), "copy_id")
        except ValueError as exc:
            return error(str(exc))
        librarian = Librarian.query.filter_by(user_id=int(get_jwt_identity())).first()
        if not librarian:
            return error("The logged-in account has no librarian profile.", 403)
        try:
            # Lock the selected copy row so two simultaneous requests cannot issue it twice.
            copy = BookCopy.query.filter_by(copy_id=copy_id).with_for_update().first()
            member = db.session.get(Member, member_id)
            if not copy:
                return error("Book copy not found.", 404)
            if not member or member.member_status != "active":
                return error("Member does not exist or is inactive.", 400)
            if copy.copy_status != "available":
                return error("This copy is not available.", 409)
            active_count = Loan.query.filter_by(member_id=member_id, status="active").count()
            if active_count >= app.config["MAX_ACTIVE_LOANS"]:
                return error("Member has reached the borrowing limit.", 400)
            issue_day = date.today()
            due_day = issue_day + timedelta(days=app.config["LOAN_PERIOD_DAYS"])
            loan = Loan(copy_id=copy_id, member_id=member_id,
                        librarian_id=librarian.librarian_id,
                        issue_date=issue_day, due_date=due_day, status="active")
            copy.copy_status = "issued"
            db.session.add(loan)
            db.session.commit()
            return jsonify({"message": "Book issued successfully.", "loan": loan_json(loan)}), 201
        except Exception:
            db.session.rollback()
            raise

    @app.get("/api/loans")
    @role_required("admin", "librarian")
    def list_loans():
        status = request.args.get("status")
        query = Loan.query
        if status in ("active", "returned"):
            query = query.filter_by(status=status)
        return jsonify([loan_json(l) for l in query.order_by(Loan.issue_date.desc()).all()])

    @app.get("/api/me/loans")
    @jwt_required()
    def my_loans():
        user_id = int(get_jwt_identity())
        member = Member.query.filter_by(user_id=user_id).first()
        if not member:
            return error("This account is not linked to a member profile.", 404)
        return jsonify([loan_json(l) for l in Loan.query.filter_by(member_id=member.member_id)
                        .order_by(Loan.issue_date.desc()).all()])

    @app.post("/api/loans/<int:loan_id>/return")
    @role_required("admin", "librarian")
    def return_book(loan_id):
        loan = Loan.query.filter_by(loan_id=loan_id).with_for_update().first()
        if not loan:
            return error("Loan not found.", 404)
        if loan.status != "active":
            return error("This loan has already been returned.", 409)
        copy = BookCopy.query.filter_by(copy_id=loan.copy_id).with_for_update().first()
        loan.status = "returned"
        loan.return_date = date.today()
        copy.copy_status = "available"
        db.session.commit()
        return jsonify({"message": "Book returned successfully.", "loan": loan_json(loan)})

    @app.get("/api/overdue")
    @role_required("admin", "librarian")
    def overdue():
        loans = Loan.query.filter(Loan.status == "active", Loan.due_date < date.today()).all()
        return jsonify([loan_json(l) for l in loans])

    # -------------------------------- Reports ----------------------------------
    @app.get("/api/reports/summary")
    @role_required("admin", "librarian")
    def report_summary():
        return jsonify({
            "total_titles": Book.query.filter_by(status="active").count(),
            "total_copies": BookCopy.query.filter(BookCopy.copy_status != "inactive").count(),
            "available_copies": BookCopy.query.filter_by(copy_status="available").count(),
            "issued_copies": BookCopy.query.filter_by(copy_status="issued").count(),
            "active_members": Member.query.filter_by(member_status="active").count(),
            "active_loans": Loan.query.filter_by(status="active").count(),
            "overdue_loans": Loan.query.filter(Loan.status == "active",
                                                Loan.due_date < date.today()).count(),
            "returned_loans": Loan.query.filter_by(status="returned").count()
        })

    @app.get("/api/reports/inventory")
    @role_required("admin", "librarian")
    def inventory_report():
        rows = db.session.query(Book.category, func.count(BookCopy.copy_id)).join(
            BookCopy, Book.book_id == BookCopy.book_id
        ).filter(Book.status == "active", BookCopy.copy_status != "inactive"
        ).group_by(Book.category).all()
        return jsonify([{"category": category, "copies": count} for category, count in rows])

    @app.errorhandler(404)
    def not_found(_):
        return jsonify({"error": "Endpoint not found."}), 404

    return app

app = create_app()

# Models are declared inside create_app; this helper provides a clear CLI startup.
if __name__ == "__main__":
    app.run(debug=True)
