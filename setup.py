"""The one thing pyproject.toml cannot say: the examples go into the wheel.

They live at the root of the repository, where a reader of it looks for them, and a wheel holds
only what is under ``src/``. So an install from PyPI had none: Home opened empty, the tour had
no circuit to walk through, and the first page of the documentation starts from an example.
They are copied beside the code as the wheel is built, where ``ui.main.examples_dir`` finds
them, and MANIFEST.in puts them in the sdist, which the wheel is built from.
"""

from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py

EXAMPLES = Path("examples")


def example_files() -> list[Path]:
    """The same files ``perfboard-studio.spec`` puts in the installers: a project folder is
    walked into, and its ``outputs/``, which the tool wrote from it, is left out."""
    return [
        path
        for path in sorted(EXAMPLES.rglob("*"))
        if path.is_file()
        and "outputs" not in path.relative_to(EXAMPLES).parts
        and (path.suffix in {".perf", ".net", ".ino", ".hex"} or path.name == "README.md")
    ]


class BuildWithExamples(build_py):
    def run(self) -> None:
        super().run()
        if self.editable_mode:
            return  # a checkout has them where they are
        for source in example_files():
            target = Path(self.build_lib, "perfboard_studio", source)
            self.mkpath(str(target.parent))
            self.copy_file(str(source), str(target))


setup(cmdclass={"build_py": BuildWithExamples})
