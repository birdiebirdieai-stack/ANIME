"""
Fonctions d'easing pour des animations fluides.
Chaque fonction prend t ∈ [0, 1] et retourne une valeur ∈ [0, 1].
"""
import math


def linear(t: float) -> float:
    return t

def ease_in_quad(t: float) -> float:
    return t * t

def ease_out_quad(t: float) -> float:
    return t * (2 - t)

def ease_in_out_quad(t: float) -> float:
    return 2 * t * t if t < 0.5 else -1 + (4 - 2 * t) * t

def ease_in_cubic(t: float) -> float:
    return t ** 3

def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3

def ease_in_out_cubic(t: float) -> float:
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2

def ease_out_back(t: float) -> float:
    """Léger dépassement puis retour — parfait pour les pop-in de bulles."""
    c1 = 1.70158
    c3 = c1 + 1
    return 1 + c3 * (t - 1) ** 3 + c1 * (t - 1) ** 2

def ease_out_elastic(t: float) -> float:
    """Rebond élastique — pour les entrées de personnages."""
    if t == 0 or t == 1:
        return t
    return 2 ** (-10 * t) * math.sin((t * 10 - 0.75) * (2 * math.pi) / 3) + 1

def ease_out_bounce(t: float) -> float:
    """Rebond — pour les atterrissages."""
    n1, d1 = 7.5625, 2.75
    if t < 1 / d1:
        return n1 * t * t
    elif t < 2 / d1:
        t -= 1.5 / d1
        return n1 * t * t + 0.75
    elif t < 2.5 / d1:
        t -= 2.25 / d1
        return n1 * t * t + 0.9375
    else:
        t -= 2.625 / d1
        return n1 * t * t + 0.984375

def spring(t: float, stiffness: float = 0.5) -> float:
    """Oscillation type ressort — mouvements enfantins."""
    return 1 - math.exp(-6 * t) * math.cos(stiffness * 20 * t)


# Dictionnaire pour lookup par nom
EASINGS = {
    "linear": linear,
    "ease_in": ease_in_quad,
    "ease_out": ease_out_quad,
    "ease_in_out": ease_in_out_quad,
    "ease_in_cubic": ease_in_cubic,
    "ease_out_cubic": ease_out_cubic,
    "ease_in_out_cubic": ease_in_out_cubic,
    "bounce": ease_out_bounce,
    "elastic": ease_out_elastic,
    "back": ease_out_back,
    "spring": spring,
}


def get_easing(name: str):
    """Retourne la fonction d'easing par son nom."""
    return EASINGS.get(name, ease_out_quad)


def interpolate(start: float, end: float, t: float, easing: str = "ease_out") -> float:
    """Interpole entre start et end avec la fonction d'easing donnée."""
    ease_fn = get_easing(easing)
    return start + (end - start) * ease_fn(max(0.0, min(1.0, t)))
