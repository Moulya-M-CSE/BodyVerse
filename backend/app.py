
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

# --------------------------------------------------
# APPLICATION CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

app.config["SECRET_KEY"] = os.getenv("SECRET_KEY")
app.config["JWT_SECRET_KEY"] = os.getenv("JWT_SECRET_KEY")
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=1)
app.config["JWT_TOKEN_LOCATION"] = ["headers"]
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024

database_url = os.getenv("DATABASE_URL", "sqlite:///bodyverse.db")

# Compatibility with some PostgreSQL hosting providers.
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url

if not app.config["SECRET_KEY"] or not app.config["JWT_SECRET_KEY"]:
    raise RuntimeError(
        "Set SECRET_KEY and JWT_SECRET_KEY as environment variables."
    )

allowed_origins = [
    origin.strip()
    for origin in os.getenv(
        "FRONTEND_ORIGINS",
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]

CORS(
    app,
    resources={r"/api/*": {"origins": allowed_origins}},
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


# --------------------------------------------------
# DATABASE MODELS
# --------------------------------------------------

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(
        db.String(255), unique=True, nullable=False, index=True
    )
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    profiles = db.relationship(
        "Profile",
        backref="owner",
        cascade="all, delete-orphan"
    )


class Profile(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False, index=True
    )
    name = db.Column(db.String(100), nullable=False)
    age = db.Column(db.Integer, nullable=False)
    height_cm = db.Column(db.Float, nullable=False)
    weight_kg = db.Column(db.Float, nullable=False)
    activity_level = db.Column(db.String(40), nullable=False)
    created_at = db.Column(
        db.DateTime,
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    habits = db.relationship(
        "HabitEntry",
        backref="profile",
        cascade="all, delete-orphan"
    )


class HabitEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer, db.ForeignKey("user.id"), nullable=False, index=True
    )

    profile_id = db.Column(
        db.Integer, db.ForeignKey("profile.id"), nullable=False, index=True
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
        UniqueConstraint(
            "profile_id",
            "entry_date",
            name="one_habit_entry_per_profile_per_day"
        ),
    )


# --------------------------------------------------
# COMMON HELPERS
# --------------------------------------------------

def success(message, data=None, status=200):
    response = {
        "status": "success",
        "message": message
    }

    if data is not None:
        response.update(data)

    return jsonify(response), status


def error(message, status=400):
    return jsonify({
        "status": "error",
        "message": message
    }), status


def current_user_id():
    return int(get_jwt_identity())


def get_owned_profile(profile_id):
    return Profile.query.filter_by(
        id=profile_id,
        user_id=current_user_id()
    ).first()


def serialize_user(user):
    return {
        "id": user.id,
        "name": user.name,
        "email": user.email,
        "created_at": user.created_at.isoformat()
    }


def calculate_bmi(height_cm, weight_kg):
    height_m = height_cm / 100
    return round(weight_kg / (height_m * height_m), 1)


def serialize_profile(profile):
    return {
        "id": profile.id,
        "name": profile.name,
        "age": profile.age,
        "height_cm": profile.height_cm,
        "weight_kg": profile.weight_kg,
        "bmi": calculate_bmi(profile.height_cm, profile.weight_kg),
        "activity_level": profile.activity_level,
        "created_at": profile.created_at.isoformat()
    }


def serialize_habit(entry):
    return {
        "id": entry.id,
        "profile_id": entry.profile_id,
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


# --------------------------------------------------
# HEALTH CHECK
# --------------------------------------------------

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


# --------------------------------------------------
# REGISTRATION
# --------------------------------------------------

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
        return error("An account with this email already exists.", 409)

    user = User(
        name=name,
        email=email,
        password_hash=generate_password_hash(password)
    )

    try:
        db.session.add(user)
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Registration failed")
        return error("Unable to create account. Please try again.", 500)

    return success(
        "Your BodyVerse account has been created. Please log in.",
        status=201
    )


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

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

    return success(
        "Login successful.",
        {
            "access_token": token,
            "user": serialize_user(user)
        }
    )


# --------------------------------------------------
# CURRENT USER / ACCOUNT
# --------------------------------------------------

@app.get("/api/auth/me")
@jwt_required()
def get_current_user():
    user = db.session.get(User, current_user_id())

    if not user:
        return error("Account not found.", 404)

    return success("Account details retrieved.", {
        "user": serialize_user(user)
    })


@app.patch("/api/auth/me")
@jwt_required()
def update_current_user():
    user = db.session.get(User, current_user_id())

    if not user:
        return error("Account not found.", 404)

    data = request.get_json(silent=True) or {}

    if "name" in data:
        name = str(data["name"]).strip()

        if not name or len(name) > 100:
            return error("Enter a valid name.")

        user.name = name

    db.session.commit()

    return success("Account updated.", {
        "user": serialize_user(user)
    })


# --------------------------------------------------
# DIGITAL TWIN PROFILES
# --------------------------------------------------

@app.get("/api/profiles")
@jwt_required()
def get_profiles():
    profiles = Profile.query.filter_by(
        user_id=current_user_id()
    ).order_by(Profile.created_at.desc()).all()

    return success("Profiles retrieved.", {
        "profiles": [serialize_profile(p) for p in profiles]
    })


@app.post("/api/profiles")
@jwt_required()
def create_profile():
    data = request.get_json(silent=True) or {}

    if Profile.query.filter_by(user_id=current_user_id()).count() >= 5:
        return error("You can create a maximum of five profiles.")

    try:
        name = str(data["name"]).strip()
        age = int(data["age"])
        height = float(data["height_cm"])
        weight = float(data["weight_kg"])
        activity = str(data["activity_level"]).strip().lower()

        if not name or len(name) > 100:
            return error("Enter a valid profile name.")

        if not 1 <= age <= 120:
            return error("Age must be between 1 and 120.")

        if not 50 <= height <= 250:
            return error("Height must be between 50 and 250 cm.")

        if not 10 <= weight <= 400:
            return error("Weight must be between 10 and 400 kg.")

        if activity not in ["low", "moderate", "high", "athlete"]:
            return error("Choose a valid activity level.")

    except (KeyError, TypeError, ValueError):
        return error("Please enter all profile details correctly.")

    profile = Profile(
        user_id=current_user_id(),
        name=name,
        age=age,
        height_cm=height,
        weight_kg=weight,
        activity_level=activity
    )

    db.session.add(profile)
    db.session.commit()

    return success(
        "Digital twin profile created.",
        {"profile": serialize_profile(profile)},
        201
    )


@app.put("/api/profiles/<int:profile_id>")
@jwt_required()
def update_profile(profile_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

    data = request.get_json(silent=True) or {}

    try:
        if "name" in data:
            name = str(data["name"]).strip()
            if not name or len(name) > 100:
                return error("Enter a valid profile name.")
            profile.name = name

        if "age" in data:
            age = int(data["age"])
            if not 1 <= age <= 120:
                return error("Invalid age.")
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
        return error("Invalid profile details.")

    db.session.commit()

    return success("Profile updated.", {
        "profile": serialize_profile(profile)
    })


@app.delete("/api/profiles/<int:profile_id>")
@jwt_required()
def delete_profile(profile_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

    db.session.delete(profile)
    db.session.commit()

    return success("Profile and its associated habit records deleted.")


# --------------------------------------------------
# DAILY HABITS
# --------------------------------------------------

@app.get("/api/profiles/<int:profile_id>/habits")
@jwt_required()
def get_habits(profile_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

    entries = HabitEntry.query.filter_by(
        profile_id=profile.id,
        user_id=current_user_id()
    ).order_by(HabitEntry.entry_date.desc()).all()

    return success("Habit history retrieved.", {
        "habits": [serialize_habit(entry) for entry in entries]
    })


@app.post("/api/profiles/<int:profile_id>/habits")
@jwt_required()
def save_habit(profile_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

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
            return error("Water intake must be between 0 and 20 litres.")

        if not 0 <= screen <= 24:
            return error("Screen time must be between 0 and 24 hours.")

        if not 1 <= stress <= 10:
            return error("Stress must be between 1 and 10.")

    except (KeyError, TypeError, ValueError):
        return error("Please provide valid daily habit details.")

    entry = HabitEntry.query.filter_by(
        profile_id=profile.id,
        user_id=current_user_id(),
        entry_date=entry_date
    ).first()

    if entry is None:
        entry = HabitEntry(
            user_id=current_user_id(),
            profile_id=profile.id,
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

    return success(
        "Daily habits saved.",
        {"habit": serialize_habit(entry)}
    )


@app.delete("/api/profiles/<int:profile_id>/habits/<int:habit_id>")
@jwt_required()
def delete_habit(profile_id, habit_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

    entry = HabitEntry.query.filter_by(
        id=habit_id,
        profile_id=profile.id,
        user_id=current_user_id()
    ).first()

    if not entry:
        return error("Habit record not found.", 404)

    db.session.delete(entry)
    db.session.commit()

    return success("Habit record deleted.")


# --------------------------------------------------
# DASHBOARD SUMMARY
# --------------------------------------------------

@app.get("/api/profiles/<int:profile_id>/dashboard")
@jwt_required()
def dashboard_summary(profile_id):
    profile = get_owned_profile(profile_id)

    if not profile:
        return error("Profile not found.", 404)

    entries = HabitEntry.query.filter_by(
        profile_id=profile.id,
        user_id=current_user_id()
    ).order_by(HabitEntry.entry_date.desc()).limit(7).all()

    latest = serialize_habit(entries[0]) if entries else None

    return success("Dashboard data retrieved.", {
        "profile": serialize_profile(profile),
        "latest_habit": latest,
        "recent_habits": [serialize_habit(item) for item in entries],
        "total_recorded_days": HabitEntry.query.filter_by(
            profile_id=profile.id,
            user_id=current_user_id()
        ).count()
    })


# --------------------------------------------------
# ERROR HANDLING
# --------------------------------------------------

@app.errorhandler(404)
def not_found(_error):
    return error("The requested resource was not found.", 404)


@app.errorhandler(413)
def request_too_large(_error):
    return error("Request is too large.", 413)


@app.errorhandler(429)
def too_many_requests(_error):
    return error("Too many requests. Please try again later.", 429)


@app.errorhandler(500)
def internal_error(_error):
    db.session.rollback()
    return error("An unexpected server error occurred.", 500)


@jwt.unauthorized_loader
def missing_token(_reason):
    return error("Please log in to access this resource.", 401)


@jwt.invalid_token_loader
def invalid_token(_reason):
    return error("Invalid login token. Please log in again.", 401)


@jwt.expired_token_loader
def expired_token(_header, _payload):
    return error("Your session has expired. Please log in again.", 401)


# --------------------------------------------------
# DATABASE INITIALIZATION
# --------------------------------------------------

with app.app_context():
    db.create_all()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", 5000)),
        debug=False
    )
