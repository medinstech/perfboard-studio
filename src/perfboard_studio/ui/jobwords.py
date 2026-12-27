"""What a circuit's own program is called and what to try while it runs (``perfboard_studio.jobs``),
in the window's language: the engine has ids, and a word the interface says is written here."""

from __future__ import annotations

from ..jobs import Job
from .i18n import t


def job_names() -> dict[str, str]:
    """``jobs.JOB_NAMES`` in the window's language."""
    return {
        "traffic-light": t("Run the traffic light"),
        "keypad-lock": t("Run the door lock"),
        "card-gate": t("Run the gate"),
        "plant-watering": t("Run the plant watering"),
        "motion-lamp": t("Run the motion lamp"),
        "distance-alarm": t("Run the distance alarm"),
        "thermometer": t("Run the thermometer"),
        "knob-servo": t("Turn the servo with the knob"),
    }


def job_hints() -> dict[str, str]:
    """``jobs.JOB_HINTS`` in the window's language, with their fields still open."""
    return {
        "traffic-light": t("Red, then green, then yellow, over and over."),
        "traffic-light-button": t("Hold {button} while it is green: it turns red sooner."),
        "keypad-lock": t("Type {code} on {keypad}: {lock} opens for three seconds."),
        "card-gate": t("Hold a card to {reader}: the first one it sees is the one that opens the gate."),
        "plant-watering": t("The pump runs for two seconds at a time while {sensor} finds the soil dry. Make it wet, and it stops."),
        "motion-lamp": t("Let {sensor} see somebody: {lamp} is on for as long as it does."),
        "distance-alarm": t("Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster it beeps."),
        "thermometer": t("Change the temperature at {sensor}: {display} follows within two seconds."),
        "knob-servo": t("Turn {knob}: {servo} turns with it."),
    }


def said(job: Job) -> tuple[str, str]:
    """A job's name and its hint, as the window says them."""
    return job_names()[job.id], job.says(job_hints()[job.hint])
