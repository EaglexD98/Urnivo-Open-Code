"""Exact D'Hondt arithmetic, independent of the source of the supplied votes."""
from dataclasses import dataclass
from fractions import Fraction
from numbers import Integral
from typing import Mapping


@dataclass(frozen=True)
class Quotient:
    list_id: str
    divisor: int
    value: Fraction
    status: str


@dataclass(frozen=True)
class Allocation:
    seats: dict[str, int]
    ranking: tuple[Quotient, ...]
    pending: int
    tied_lists: tuple[str, ...]
    has_votes: bool


def allocate_seats(votes: Mapping[str, int], seats: int) -> Allocation:
    if isinstance(seats, bool) or not isinstance(seats, Integral) or not 1 <= seats <= 100:
        raise ValueError("Los puestos a repartir deben ser un entero entre 1 y 100.")
    for key, count in votes.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Cada lista debe tener un identificador no vacío.")
        if isinstance(count, bool) or not isinstance(count, Integral) or count < 0:
            raise ValueError("Los votos deben ser enteros no negativos.")
    assigned = {key: 0 for key in votes}
    quotients = [(Fraction(int(count), divisor), key, divisor)
                 for key, count in votes.items() if count > 0
                 for divisor in range(1, int(seats) + 1)]
    # IDs order the display only. They never break a tie for the final seat.
    quotients.sort(key=lambda item: (-item[0], item[1], item[2]))
    if not quotients:
        return Allocation(assigned, (), int(seats), (), False)
    cutoff = quotients[int(seats) - 1][0]
    above = sum(value > cutoff for value, _, _ in quotients)
    tied = [(key, divisor) for value, key, divisor in quotients if value == cutoff]
    available = int(seats) - above
    unresolved = len(tied) > available
    ranking = []
    for value, key, divisor in quotients:
        if value > cutoff or (value == cutoff and not unresolved):
            assigned[key] += 1
            status = "Asignado"
        elif value == cutoff:
            status = "Empate pendiente"
        else:
            status = "Fuera del reparto"
        ranking.append(Quotient(key, divisor, value, status))
    return Allocation(assigned, tuple(ranking), available if unresolved else 0,
                      tuple(key for key, _ in tied) if unresolved else (), True)
