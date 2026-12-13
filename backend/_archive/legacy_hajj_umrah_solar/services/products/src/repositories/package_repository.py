"""Composition access for ``product_package_items``.

Planned surface:

* ``load(cur, tenant_id, package_id)`` — components ordered by name, joined to
  ``products`` for the display line, with ``quantity`` and unit price.
* ``replace(cur, tenant_id, package_id, items)`` — delete-then-insert inside
  the caller's transaction (the table has no soft delete).
* ``components_of(cur, tenant_id, component_product_id)`` — which packages use
  a product, so a delete can be reported before the RESTRICT foreign key
  raises.

Tenant must be passed explicitly; the composite checks in ``PackageHandler``
rely on these rows never crossing tenants.
"""

from __future__ import annotations
