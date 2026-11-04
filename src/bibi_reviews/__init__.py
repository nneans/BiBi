"""BiBi review analysis. Importing the package pins the process to this PC's E-cores (cpu.py)."""
from .cpu import pin_to_efficiency_cores

pin_to_efficiency_cores()
