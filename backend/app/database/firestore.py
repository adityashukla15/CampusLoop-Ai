"""Provide firestore application functionality."""

from functools import lru_cache

from firebase_admin import firestore

from app.core.firebase import get_firebase_app


@lru_cache
def get_firestore_client():
    """
    Return a cached Firestore client using Firebase Admin.
    """

    firebase_app = get_firebase_app()

    return firestore.client(app=firebase_app)
