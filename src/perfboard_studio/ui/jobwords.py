"""What a circuit's own program is called and what to try while it runs (``perfboard_studio.jobs``),
in the window's language: the engine has ids, and a word the interface says is written here."""

from __future__ import annotations

from collections.abc import Collection, Sequence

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
        "parking-aid": t("Run the parking sensor"),
        "distance-alarm": t("Run the distance alarm"),
        "distance-shake": t("Feel how near it is"),
        "warm-fan": t("Run the fan when it is warm"),
        "thermometer": t("Run the thermometer"),
        "knob-servo": t("Turn the servo with the knob"),
        "knob-servos": t("Turn each servo with its own knob"),
        "button-switch": t("Switch it with the button"),
        "running-light": t("Run the lights"),
        "stopwatch": t("Run the stopwatch"),
        "scrolling-text": t("Scroll the words"),
        "rainbow-strip": t("Run the rainbow"),
        "clock": t("Run the clock"),
        "thermostat": t("Run the thermostat"),
        "reaction-game": t("Play the reaction game"),
        "remote-lamp": t("Run the lamp on the remote"),
        "dark-lamp": t("Run the lamp for the dark"),
        "robot-avoid": t("Drive the robot"),
        "robot-drive": t("Drive the robot"),
        "stepper-turn": t("Turn the stepper motor"),
        "music-player": t("Play the music"),
        "knob-dimmer": t("Set it with the knob"),
        "level-bar": t("Show how much with the lights"),
        "power-meter": t("Run the power meter"),
        "hot-thermometer": t("Run the oven thermometer"),
        "door-alarm": t("Run the door alarm"),
        "tank-filler": t("Fill the tank"),
        "doorbell": t("Run the doorbell"),
        "dice": t("Roll the dice"),
        "pulse-meter": t("Measure your pulse"),
        "door-opener": t("Open the door with the button"),
        "temperature-logger": t("Log the temperature"),
        "phone-lamp": t("Run the lamp from the phone"),
        "phone-robot": t("Drive the robot from the phone"),
        "phone-relays": t("Switch the relays from the phone"),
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
        "parking-aid": t("Bring something nearer to {sensor}: yellow from {near} cm and red from {stop} cm, and it beeps faster."),
        "distance-alarm": t("Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster it beeps."),
        "thermometer": t("Change the temperature at {sensor}: {display} follows within two seconds."),
        "knob-servo": t("Turn {knob}: {servo} turns with it."),
        "knob-servos": t("Turn {knob}: {servo} turns with it. Every other knob has a servo of its own."),
        "button-switch": t("Press {button}: {load} goes on, and off at the next press."),
        "running-light": t("The LEDs light one after another."),
        "level-bar": t("Turn {sensor}: the further it is turned, the more of the LEDs light."),
        "level-bar-sensor": t("The more {sensor} senses, the more of the LEDs light."),
        "running-light-button": t("The LEDs light one after another. Hold {button} and all of them are on."),
        "scrolling-text": t("HELLO runs across {display}. Type other words in the serial monitor and send them."),
        "stopwatch": t("The display shows the minutes and the seconds since it started."),
        "stopwatch-button": t("The display shows the minutes and the seconds. Press {button} and it starts again from zero."),
        "rainbow-strip": t("A rainbow runs along {strip}."),
        "rainbow-strip-knob": t("A rainbow runs along {strip}. {knob} sets how bright it is."),
        "clock": t("The display shows the time {clock} keeps and how warm it is."),
        "clock-button": t("The display shows the time {clock} keeps and how warm it is. Hold {button} to set it: slowly at first, then ten minutes at a time."),
        "distance-shake": t("Bring something nearer than {near} cm to {sensor}: the nearer it is, the faster {motor} shakes."),
        "warm-fan": t("Warm {sensor} above {warm} °C: {fan} runs until it is two degrees cooler."),
        "thermostat": t("Turn {knob} above the temperature at {sensor}: {heater} goes on, and off when it is warm enough."),
        "reaction-game": t("Press {button} as soon as {light} is on, and not before. The display shows how fast you were."),
        "remote-lamp": t("Press a key of a remote control in front of {eye}: {lamp} goes on, and off at the next key."),
        "dark-lamp": t("Make it dark at {sensor}: {lamp} goes on. {knob} sets how dark that is."),
        "robot-avoid": t("The robot drives on until {sensor} sees something nearer than {near} cm, then it backs off and turns."),
        "robot-drive": t("Forwards, a turn each way and back, over and over."),
        "stepper-turn": t("A whole turn one way and a whole turn back, starting and stopping gently."),
        "music-player": t("{player} plays one track after another."),
        "music-player-button": t("{player} plays one track after another. Press {button} for the next one."),
        "knob-dimmer": t("Turn {knob}: {load} gets brighter or dimmer with it."),
        "knob-dimmer-motor": t("Turn {knob}: {load} turns faster or slower with it."),
        "hot-thermometer": t("Turn up the heat at {sensor}: {display} follows. It says when no thermocouple is on it."),
        "power-meter": t("{display} shows the voltage and the current that {sensor} measures, twice a second."),
        "door-alarm": t("It beeps while the door at {door} is open. Shut it, and it is quiet."),
        "tank-filler": t("The pump runs until {float} says that the tank is full. After {seconds} seconds it stops in any case."),
        "doorbell": t("Press {button}: {bell} plays two notes, and again at the next press."),
        "dice": t("Press {button}: a die rolls on {display} and stops on one to six."),
        "pulse-meter": t("Lay a finger on {sensor} and keep it still: {display} draws each heartbeat and counts them."),
        "door-opener": t("Press {button}: {lock} opens for three seconds and locks again."),
        "temperature-logger": t("{sensor} is read every ten seconds, and a line for it goes into log.csv on the card in {card}."),
        "phone-lamp": t("Send 1 from the phone connected to {air}: {lamp} goes on. A 0 switches it off."),
        "phone-robot": t("Send F, B, L or R from the phone connected to {air}: the robot goes that way for a second. S stops it."),
        "phone-relays": t("Send 1 from the phone connected to {air}: the first relay of {relays} goes on, and off at the next 1. Each of the others has its own number, and a 0 switches them all off."),
    }


def said(job: Job) -> tuple[str, str]:
    """A job's name and its hint, as the window says them."""
    return job_names()[job.id], job.says(job_hints()[job.hint])


def titles(jobs: Sequence[Job], refs: Collection[str]) -> list[str]:
    """What each of a controller's jobs is called, and beside another of its kind the first part
    its hint speaks of: ``refs`` are the references of the board's parts."""
    names = job_names()
    kinds = [job.id for job in jobs]
    marks = [next((said for _, said in job.fields if said in refs), "") for job in jobs]
    return [f"{names[job.id]} · {mark}" if mark and kinds.count(job.id) > 1 else names[job.id]
            for job, mark in zip(jobs, marks, strict=True)]


def writes(job: Job) -> bool:
    """Whether it does something with a line typed in the serial monitor."""
    return job.id == "scrolling-text"


def steers(job: Job) -> bool:
    """Whether those letters drive something: laid out as the keys that drive a car, and each sent
    again for as long as its button is held. A relay that went over at each would never rest."""
    return job.id == "phone-robot"


def sends(job: Job) -> tuple[str, tuple[tuple[str, str], ...]] | None:
    """The part a phone is connected to, where the job is worked from one: each letter there is to
    send it, and what that does."""
    letters = {
        "phone-lamp": (("1", t("Switch On")), ("0", t("Switch Off"))),
        "phone-robot": (("F", t("Forwards")), ("L", t("Turn Left")), ("S", t("Stop")), ("R", t("Turn Right")), ("B", t("Backwards"))),
        "phone-relays": (*((str(n), t("Relay {n}").format(n=n)) for n in range(1, len(job.pins) - 1)), ("0", t("All Off"))),
    }.get(job.id)
    return None if letters is None else (dict(job.fields)["air"], letters)
