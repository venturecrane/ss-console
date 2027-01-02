"""The Core System's components, each in its own folder (docs/handbook/product-definition.md).

Every ``__init__.py`` here imports nothing: the Broker and the ops workspace import single modules
from this package, and neither has Hermes or sentry. ``tests/test_package.py`` holds that.
"""
