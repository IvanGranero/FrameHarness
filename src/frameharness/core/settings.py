"""Settings the core reads. The host stores them; the core only takes the values."""

from dataclasses import dataclass


@dataclass
class CoreSettings:
    send_cell_values: bool = True
    sample_rows: int = 20
    cell_chars: int = 200
    result_chars: int = 8000
    disabled_modules: tuple[str, ...] = ()
