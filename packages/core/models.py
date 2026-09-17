"""Import every ORM model module so `Base.metadata` is complete.

Alembic's env.py imports only this module. When you add a model module,
add one import line here — `alembic check` in CI fails if you forget.
"""

from packages.core.accounts import models as accounts_models  # noqa: F401
from packages.core.corpus import models as corpus_models  # noqa: F401
from packages.core.intake import models as intake_models  # noqa: F401
from packages.core.relief import models as relief_models  # noqa: F401
