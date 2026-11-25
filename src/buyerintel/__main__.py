"""`python -m buyerintel` -> the Typer app (04_M9 s11: the UI starts the
worker subprocess with `[sys.executable, '-m', 'buyerintel', 'work', ...]`)."""
from buyerintel.cli import app

app()
