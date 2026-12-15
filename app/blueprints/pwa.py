from flask import Blueprint, jsonify, render_template, send_from_directory
from sqlalchemy import text

from app.extensions import db

pwa_bp = Blueprint("pwa", __name__)


@pwa_bp.get("/manifest.json")
def manifest():
    return send_from_directory("static", "manifest.json", mimetype="application/manifest+json")


@pwa_bp.get("/sw.js")
def service_worker():
    resp = send_from_directory("static", "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return resp


@pwa_bp.get("/offline")
def offline():
    return render_template("pwa/offline.html")


@pwa_bp.get("/health")
def health():
    db.session.execute(text("SELECT 1"))
    return jsonify({"ok": True, "status": "healthy", "app": "Lectryx"})
