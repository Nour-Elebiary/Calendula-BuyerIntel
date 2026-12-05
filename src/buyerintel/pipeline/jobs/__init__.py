"""Real pipeline job handlers (04_M9 s6.2).

One module per job-type family; importing the package registers all of
them in `pipeline.registry.REGISTRY` (the worker imports the package).
"""

from buyerintel.pipeline.jobs import (
    access,  # noqa: F401 - registers on import (M10.2.5)
    door_a,  # noqa: F401 - registers on import
    door_b,  # noqa: F401 - registers on import (M9.5.7)
    enrich,  # noqa: F401 - registers on import
    maps,  # noqa: F401 - registers on import (M10.8.5)
)
