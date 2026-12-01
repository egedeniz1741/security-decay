"""Mutation operators; importing this package registers all of them."""

from mutants.operators import auth, config, ownership, query, structure  # noqa: F401
from mutants.operators.base import REGISTRY, Operator

__all__ = ["REGISTRY", "Operator"]
