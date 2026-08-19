"""Claim verification against a typed PolicyModule.

Import concrete symbols from their modules, e.g.::

    from app.verifier.models import Finding, VerificationResult
    from app.verifier.verification import verify_claim

This package initializer intentionally does not re-export implementation
symbols so importing a leaf module does not eagerly pull the full
verifier/solver graph.
"""
