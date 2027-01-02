"""Every user-facing error, as what failed and what to do (ADR 0035 Decision 10, #234 AC-42).

A ``Problem`` is two sentences: ``text`` says what failed, ``fix`` says what to do next. The
macro ``problem(p)`` in ``templates/_problem.html`` draws it next to the thing that failed.
No template and no route writes error text of its own, and no model text is ever shown.

The words follow ADR 0035 Decision 9 (for example "Find meals", "Remove pick").
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Problem:
    text: str
    fix: str

    def __str__(self) -> str:
        return f"{self.text} {self.fix}"


# --- the model (find meals, replace a meal, write a recipe) --------------------------------


def model_unreachable(what: str, again: str) -> Problem:
    """Claude could not be reached or is not signed in."""
    return Problem(
        f"Couldn't {what}.",
        f"Check that Claude is reachable and signed in, then tap {again} again.",
    )


def model_unavailable(what: str, again: str) -> Problem:
    """Claude is not available right now."""
    return Problem(f"Couldn't {what}.", f"Check that Claude is reachable, then tap {again} again.")


def model_unusable(what: str, again: str) -> Problem:
    return Problem(f"Couldn't {what} because the answer was unusable.", f"Tap {again} again.")


def too_few_meals(again: str) -> Problem:
    return Problem(
        "Couldn't find enough meals that fit your profile.",
        f"Tap {again} again, or check your profile for exclusions that leave too little.",
    )


def recipe_not_written(meal: str, again: str) -> Problem:
    text = (
        f"Couldn't write a recipe for {meal} that fits your profile."
        if meal
        else ("Couldn't write a recipe that fits your profile.")
    )
    return Problem(text, f"Tap {again} again.")


# --- the week's plan -----------------------------------------------------------------------

NO_PROFILE = Problem("There is no profile yet.", "Set up your profile first.")
WEEK_CONFIRMED = Problem(
    "This week is confirmed, so it can't change.", "Reopen the week to change it."
)
WEEK_NOT_CONFIRMED = Problem("This week isn't confirmed.", "Go to this week's options.")
PICKED_CANT_REPLACE = Problem(
    "This meal is picked, so it can't be replaced.", "Remove the pick first."
)
PICK_NO_LONGER_FITS = Problem(
    "This meal no longer fits your profile, so it can't be picked.", "Pick another meal."
)
CONFIRM_BLOCKED = Problem("A picked meal no longer fits your profile.", "Remove it to confirm.")
LIST_FULL = Problem("You have picked all the meals you can here.", "Remove one pick to change.")
PLANNED_MEAL_NO_LONGER_FITS = Problem(
    "A planned meal no longer fits your profile.", "Reopen the week to change it."
)
PREVIEW_NO_LONGER_FITS = Problem(
    "This meal no longer fits your profile.", "Go back to this week's options."
)


def bad_count(low: int, high: int) -> Problem:
    return Problem(
        f"Lunches and dinners each need a whole number from {low} to {high}.",
        "Type a number in each box, then tap Find meals.",
    )


def bad_limit(low: int, high: int) -> Problem:
    return Problem(
        f"A limit must be a whole number from {low} to {high}.", "Type a number in the box."
    )


_SINGULAR = {"lunches": "lunch", "dinners": "dinner"}


def limit_below_picks(noun: str, picked: int) -> Problem:
    if picked == 1:
        noun = _SINGULAR[noun]
    return Problem(
        f"You have picked {picked} {noun}, so the limit can't be lower.",
        f"Remove some picks, or set the limit to {picked} or more.",
    )


# --- the profile form: one problem per field -----------------------------------------------

PROFILE_FORM_SUMMARY = Problem(
    "Nothing was saved.", "Check the fields below, then tap Save profile again."
)

PROFILE_FIELDS: dict[str, Problem] = {
    "servings": Problem(
        "Servings isn't a whole number from 1 to 12.", "Type a number from 1 to 12."
    ),
    "max_cook_minutes": Problem(
        "Max cook time isn't a whole number of minutes from 1 to 240.",
        "Type a number of minutes from 1 to 240.",
    ),
    "repeat_after_weeks": Problem(
        "Don't repeat for isn't a whole number of weeks from 0 to 12.",
        "Type a number of weeks from 0 to 12.",
    ),
    "skill": Problem(
        "That cooking skill isn't one of the choices.", "Choose beginner, intermediate or advanced."
    ),
    "exclusions": Problem(
        "One of the ticked exclusions isn't on the list.", "Reload the page and tick from the list."
    ),
    "form": Problem(
        "The profile couldn't be saved.", "Check the fields above, then tap Save profile again."
    ),
}


def preferences_too_long(limit: int) -> Problem:
    return Problem(
        f"Preferences can be at most {limit} characters.",
        f"Remove some text to fit {limit} characters.",
    )


# --- the grocery list (used by #249 for the background save) -------------------------------

GROCERY_NOT_SAVED_OFFLINE = Problem("Not saved.", "Check your connection, then tap to try again.")
GROCERY_NOT_SAVED_CHANGED = Problem("Not saved. This week's list changed.", "Reload the page.")


# --- feedback on a week's meals (ADR 0038) ---------------------------------------------------

# Shown above a planned meal's buttons when it no longer fits the profile; it can still be rated.
RATED_MEAL_NO_LONGER_FITS = Problem(
    "This meal no longer fits your profile.", "Tap Like or Dislike to rate it anyway."
)
BAD_RATING = Problem("That rating isn't Like or Dislike.", "Tap Like or Dislike.")
# Under a saved note whose summary failed; the rating and the note are saved (AC-1b).
NOT_SUMMARIZED = Problem(
    "This note was not summarized.", "Check that Claude is reachable, then tap Summarize again."
)
# Beside an edited key point that failed the NoteTag checks.
BAD_KEY_POINT = Problem(
    "That key point isn't valid.",
    "Type a subject of 1 to 40 letters, digits, spaces, hyphens or apostrophes.",
)


def note_too_long(limit: int) -> Problem:
    return Problem(
        f"A note can be at most {limit} characters.",
        f"Remove some text to fit {limit} characters.",
    )


def all_problems() -> list[Problem]:
    """Every fixed problem and one sample of each builder, for the tests that scan them all."""
    return [
        model_unreachable("find meals", "Find meals"),
        model_unavailable("find meals", "Find meals"),
        model_unusable("find meals", "Find meals"),
        too_few_meals("Find meals"),
        recipe_not_written("Lemon chicken", "Make a new recipe"),
        recipe_not_written("", "Get recipes"),
        NO_PROFILE,
        WEEK_CONFIRMED,
        WEEK_NOT_CONFIRMED,
        PICKED_CANT_REPLACE,
        PICK_NO_LONGER_FITS,
        CONFIRM_BLOCKED,
        LIST_FULL,
        PLANNED_MEAL_NO_LONGER_FITS,
        PREVIEW_NO_LONGER_FITS,
        bad_count(1, 20),
        bad_limit(0, 14),
        limit_below_picks("lunches", 3),
        PROFILE_FORM_SUMMARY,
        *PROFILE_FIELDS.values(),
        preferences_too_long(2000),
        GROCERY_NOT_SAVED_OFFLINE,
        GROCERY_NOT_SAVED_CHANGED,
        RATED_MEAL_NO_LONGER_FITS,
        BAD_RATING,
        NOT_SUMMARIZED,
        BAD_KEY_POINT,
        note_too_long(500),
    ]
