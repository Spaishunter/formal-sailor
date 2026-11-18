"""Small helpers shared by the simulator packages and the planners.

- ``angles``: compass bearings, angle wrapping, speed/direction <-> components
- ``maps``: loading and joining map datasets, the ``imshow`` extent
- ``timeutil``: date ranges on a map's time axis
- ``stats``: confidence intervals and the per-controller grouping of mission rows
- ``navigation``: steering helpers that controllers share
- ``device``: compute device for the optional PyTorch rollouts
- ``parallel``: process pools that work with fork (Linux, macOS) and spawn (Windows)
- ``jsonio``: ``to_json``, the ``json.dump`` default for numpy values
- ``plotting``: the map background shared by the result figures

Each module is standalone and imports nothing from the rest of ``simulator``
except ``engine`` types for annotations, and never ``planners`` (see
``doc/codedoc/utils/utils.md``).
"""
