"""Policy formalization components.

Import concrete helpers from their modules, e.g.::

    from app.policy_builder.discourse import process_text
    from app.policy_builder.linting import lint_module
    from app.policy_builder.intake import diagnose_policy_unit

This package initializer intentionally does not re-export implementation
symbols so importing a leaf module (discourse, relation_rules, …) does not
eagerly pull Z3 via linting.
"""
