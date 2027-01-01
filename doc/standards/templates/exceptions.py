"""
Project domain exceptions.

Every domain error derives from ProjectError, so an entry point catches one
class to print a clean message instead of a traceback, while business code
raises the specific subclass and chains the cause with `raise ... from err`
(project_standards.md, 05.02). Add one subclass per failure the user can act
on; keep system exceptions out of the hierarchy and let them propagate to
`logger.exception()`.
"""

__all__ = ["ConfigError", "ProjectError", "ValidationError"]


class ProjectError(Exception):
    """Base class of every domain error of the project."""


class ConfigError(ProjectError):
    """A settings file misses a key or holds a value the project cannot use."""


class ValidationError(ProjectError):
    """Input data failed a validation rule; the message names the field."""
