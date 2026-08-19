"""Optional secondary solver adapters (cvc5).

Z3 is the mandatory kernel solver (via ``app.compiler``). cvc5 bindings are
an optional assurance extra. Import concrete symbols from their modules::

    from app.solvers.cvc5_runner import CVC5Rechecker

This package initializer intentionally does not re-export cvc5 classes so
``import app.solvers`` does not require the optional cvc5 dependency.
"""
