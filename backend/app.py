
import os
import re
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import (
    JWTManager,
    create_access_token,
    get_jwt_identity,
    jwt_required,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from sqlalchemy import UniqueConstraint
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv("SECRET_KEY")
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY")
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=1)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

database_url = os.getenv("DATABASE_URL", "sqlite:///bodyverse.db")
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url

if not app.config["SECRET_KEY"] or not app.config["JWT_SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY and JWT_SECRET_KEY must be configured.")

origins = [
    item.strip()
    for item in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if item.strip()
]

CORS(
    app,
    resources={r"/api/*": {"origins": origins}},
    allow_headers=["Content-Type", "Authorization"],
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
)

db = SQLAlchemy(app)
jwt = JWTManager(app)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri=os.getenv("RATELIMIT_STORAGE_URI", "memory://")
)


# ==================================================
# DATABASE
# ==================================================

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    profile = db.relationship(
        "Profile",
        backref="owner",
        uselist=False,
        cascade="all, delete-orphan"
    )


class Profile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        unique=True,
        nullable=False
    )
    age = db.Column(db.Integer)
    height_cm = db.Column(db.Float)
    weight_kg = db.Column(db.Float)
    activity_level = db.Column(db.String(40), default="moderate")
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )


class HabitEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False,
        index=True
    )
    entry_date = db.Column(db.Date, nullable=False)
    sleep_hours = db.Column(db.Float, nullable=False)
    meal_quality = db.Column(db.String(30), nullable=False)
    late_eating = db.Column(db.Boolean, nullable=False, default=False)
    steps = db.Column(db.Integer, nullable=False)
    workout_minutes = db.Column(db.Integer, nullable=False)
    water_liters = db.Column(db.Float, nullable=False)
    screen_hours = db.Column(db.Float, nullable=False)
    stress_level = db.Column(db.Integer, nullable=False)

    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )
    updated_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    __table_args__ = (
        UniqueConstraint("user_id", "entry_date", name="one_habit_per_user_per_day"),
    )


# ==================================================
# HELPERS
# ==================================================

def success(message, data=None, status=200):
    result = {"status": "success", "message": message}
    if data is not None:
        result.update(data)
    return jsonify(result), status


def error(message, status=400):
    return jsonify({"status": "error", "message": message}), status


def user_id():
    return int(get_jwt_identity())


def get_profile():
    return Profile.query.filter_by(user_id=user_id()).first()


def serialize_user(user):
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "created_at": user.created_at.isoformat()
    }


def serialize_profile(profile):
    if not profile:
        return None

    result = {
        "id": profile.id,
        "age": profile.age,
        "height_cm": profile.height_cm,
        "weight_kg": profile.weight_kg,
        "activity_level": profile.activity_level,
        "created_at": profile.created_at.isoformat()
    }

    if profile.height_cm and profile.weight_kg:
        height_m = profile.height_cm / 100
        result["bmi"] = round(profile.weight_kg / (height_m ** 2), 1)

    return result


def serialize_habit(entry):
    return {
        "id": entry.id,
        "date": entry.entry_date.isoformat(),
        "sleep_hours": entry.sleep_hours,
        "meal_quality": entry.meal_quality,
        "late_eating": entry.late_eating,
        "steps": entry.steps,
        "workout_minutes": entry.workout_minutes,
        "water_liters": entry.water_liters,
        "screen_hours": entry.screen_hours,
        "stress_level": entry.stress_level,
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat()
    }


# ==================================================
# BASIC ROUTES
# ==================================================

@app.get("/")
def home():
    return jsonify({
        "app": "BodyVerse",
        "message": "Your Life. Your Body. Your Digital Twin.",
        "status": "success"
    })


@app.get("/api/health")
def health():
    return success("BodyVerse API is running.")


# ==================================================
# REGISTRATION
# ==================================================

@app.post("/api/auth/register")
@limiter.limit("5 per hour")
def register():
    data = request.get_json(silent=True) or {}

    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    if not name or not email or not password:
        return error("Name, email and password are required.")

    if len(name) > 100 or len(email) > 255:
        return error("Name or email is too long.")

    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return error("Enter a valid email address.")

    if len(password) < 8 or len(password) > 128:
        return error("Password must contain 8 to 128 characters.")

    if User.query.filter_by(email=email).first():
        return error("This email is already registered.", 409)

    user = User(
        name=name,
        email=email,
        password_hash=generate_password_hash(password)
    )

    try:
        db.session.add(user)
        db.session.flush()

        # Every registered user receives one personal digital twin.
        profile = Profile(user_id=user.id)
        db.session.add(profile)

        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Registration failed")
        return error("Unable to create account. Please try again.", 500)

    return success(
        "Account and personal digital twin created. Please log in.",
        status=201
    )


# ==================================================
# LOGIN AND ACCOUNT
# ==================================================

@app.post("/api/auth/login")
@limiter.limit("10 per minute")
def login():
    data = request.get_json(silent=True) or {}

    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))

    user = User.query.filter_by(email=email).first()

    if not user or not check_password_hash(user.password_hash, password):
        return error("Invalid email or password.", 401)

    token = create_access_token(identity=str(user.id))

    return success("Login successful.", {
        "access_token": token,
        "user": serialize_user(user),
        "profile": serialize_profile(user.profile)
    })


@app.get("/api/auth/me")
@jwt_required()
def me():
    user = db.session.get(User, user_id())

    if not user:
        return error("Account not found.", 404)

    return success("Account retrieved.", {
        "user": serialize_user(user),
        "profile": serialize_profile(user.profile)
    })


@app.patch("/api/auth/me")
@jwt_required()
def update_account():
    user = db.session.get(User, user_id())
    if not user:
        return error("Account not found.", 404)

    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = str(data["name"]).strip()
        if not name or len(name) > 100:
            return error("Enter a valid name.")
        user.name = name

    db.session.commit()

    return success("Account updated.", {"user": serialize_user(user)})


# ==================================================
# PERSONAL DIGITAL TWIN
# ==================================================

@app.get("/api/profile")
@jwt_required()
def get_personal_profile():
    profile = get_profile()

    if not profile:
        return error("Personal profile not found.", 404)

    return success("Personal digital twin retrieved.", {
        "profile": serialize_profile(profile)
    })


@app.put("/api/profile")
@jwt_required()
def update_personal_profile():
    profile = get_profile()

    if not profile:
        return error("Personal profile not found.", 404)

    data = request.get_json(silent=True) or {}

    try:
        if "age" in data:
            age = int(data["age"])
            if not 1 <= age <= 120:
                return error("Age must be between 1 and 120.")
            profile.age = age

        if "height_cm" in data:
            height = float(data["height_cm"])
            if not 50 <= height <= 250:
                return error("Invalid height.")
            profile.height_cm = height

        if "weight_kg" in data:
            weight = float(data["weight_kg"])
            if not 10 <= weight <= 400:
                return error("Invalid weight.")
            profile.weight_kg = weight

        if "activity_level" in data:
            activity = str(data["activity_level"]).lower()
            if activity not in ["low", "moderate", "high", "athlete"]:
                return error("Invalid activity level.")
            profile.activity_level = activity

    except (TypeError, ValueError):
        return error("Please enter valid profile details.")

    db.session.commit()

    return success("Digital twin profile updated.", {
        "profile": serialize_profile(profile)
    })


# ==================================================
# DAILY HABITS
# ==================================================

@app.get("/api/habits")
@jwt_required()
def get_habits():
    entries = HabitEntry.query.filter_by(
        user_id=user_id()
    ).order_by(HabitEntry.entry_date.desc()).all()

    return success("Habit history retrieved.", {
        "habits": [serialize_habit(entry) for entry in entries]
    })


@app.post("/api/habits")
@jwt_required()
def save_habit():
    data = request.get_json(silent=True) or {}

    try:
        entry_date = date.fromisoformat(str(data["date"]))
        sleep = float(data["sleep_hours"])
        meal = str(data["meal_quality"]).lower()
        late = data.get("late_eating", False)
        steps = int(data["steps"])
        workout = int(data["workout_minutes"])
        water = float(data["water_liters"])
        screen = float(data["screen_hours"])
        stress = int(data["stress_level"])

        if not isinstance(late, bool):
            return error("Late eating must be true or false.")
        if not 0 <= sleep <= 24:
            return error("Sleep must be between 0 and 24 hours.")
        if meal not in ["poor", "average", "good", "excellent"]:
            return error("Invalid meal quality.")
        if not 0 <= steps <= 100000:
            return error("Invalid step count.")
        if not 0 <= workout <= 1440:
            return error("Invalid workout duration.")
        if not 0 <= water <= 20:
            return error("Invalid water intake.")
        if not 0 <= screen <= 24:
            return error("Invalid screen time.")
        if not 1 <= stress <= 10:
            return error("Stress must be between 1 and 10.")

    except (KeyError, TypeError, ValueError):
        return error("Please provide all daily habit details correctly.")

    entry = HabitEntry.query.filter_by(
        user_id=user_id(),
        entry_date=entry_date
    ).first()

    if entry is None:
        entry = HabitEntry(
            user_id=user_id(),
            entry_date=entry_date,
            sleep_hours=sleep,
            meal_quality=meal,
            late_eating=late,
            steps=steps,
            workout_minutes=workout,
            water_liters=water,
            screen_hours=screen,
            stress_level=stress
        )
        db.session.add(entry)
    else:
        entry.sleep_hours = sleep
        entry.meal_quality = meal
        entry.late_eating = late
        entry.steps = steps
        entry.workout_minutes = workout
        entry.water_liters = water
        entry.screen_hours = screen
        entry.stress_level = stress

    db.session.commit()

    return success("Daily habits saved.", {
        "habit": serialize_habit(entry)
    })


@app.delete("/api/habits/<int:habit_id>")
@jwt_required()
def delete_habit(habit_id):
    entry = HabitEntry.query.filter_by(
        id=habit_id,
        user_id=user_id()
    ).first()

    if not entry:
        return error("Habit record not found.", 404)

    db.session.delete(entry)
    db.session.commit()

    return success("Habit record deleted.")


# ==================================================
# DASHBOARD
# ==================================================

@app.get("/api/dashboard")
@jwt_required()
def dashboard():
    profile = get_profile()

    if not profile:
        return error("Personal profile not found.", 404)

    entries = HabitEntry.query.filter_by(
        user_id=user_id()
    ).order_by(HabitEntry.entry_date.desc()).limit(7).all()

    total_days = HabitEntry.query.filter_by(
        user_id=user_id()
    ).count()

    return success("Dashboard information retrieved.", {
        "user": serialize_user(db.session.get(User, user_id())),
        "profile": serialize_profile(profile),
        "latest_habit": serialize_habit(entries[0]) if entries else None,
        "recent_habits": [serialize_habit(e) for e in entries],
        "total_recorded_days": total_days
    })


# ==================================================
# ERROR HANDLING
# ==================================================

@app.errorhandler(404)
def not_found(_error):
    return error("Requested resource not found.", 404)


@app.errorhandler(413)
def too_large(_error):
    return error("Request is too large.", 413)


@app.errorhandler(429)
def rate_limited(_error):
    return error("Too many requests. Please try again later.", 429)


@jwt.unauthorized_loader
def missing_token(_reason):
    return error("Please log in to access this resource.", 401)


@jwt.invalid_token_loader
def invalid_token(_reason):
    return error("Invalid login token. Please log in again.", 401)


@jwt.expired_token_loader
def expired_token(_header, _payload):
    return error("Your session has expired. Please log in again.", 401)


# ==================================================
# DATABASE INITIALIZATION
# ==================================================

with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", 5000)),
        debug=False
    )
