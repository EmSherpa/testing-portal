"""
core/grader.py
==============
Zero-cost, 100% local grading engine for the Digital Testing Portal.
No AI APIs. No internet required. Runs entirely on your school server.

QUESTION TYPES & GRADING METHOD:
  MCQ  → Exact letter match           (A / B / C / D)
  T/F  → Exact word match             (True / False)
  FILL → Fuzzy match, 2 tiers         (full or half marks)
  SAQ  → Fuzzy match, 4 tiers         (full / 75% / 30% / 10% effort)
  CODE → Subprocess execution, 3 tiers (full / 50% syntax / 10% effort)
  LAQ  → Word count check              (1 mark effort + human review flag)

HOW TO READ THIS FILE:
  Each grading function is completely self-contained.
  The router function at the bottom (route_and_grade) is the only
  function that views.py ever calls directly.
"""

import subprocess
import sys
from thefuzz import fuzz


# ════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ════════════════════════════════════════════════════════════════

def percent_of(max_marks, percentage):
    """
    Calculates a percentage of max_marks and rounds to 1 decimal.

    Why round to 1 decimal?
    Django's DecimalField stores values like 2.5 or 1.5 cleanly.
    Without rounding, floating point maths can produce values like
    1.4999999999 or 2.3000000001 which look wrong on the result page
    and can cause database validation errors.

    Examples:
      percent_of(10, 75)  → 7.5
      percent_of(4,  30)  → 1.2
      percent_of(3,  10)  → 0.3   (but grade_saq enforces minimum 0.5)
      percent_of(5, 100)  → 5.0
    """
    return round((max_marks * percentage) / 100, 1)


def word_count(text):
    """
    Counts words in a string by splitting on whitespace.
    "hello world foo" → 3
    Empty string → 0
    """
    if not text or not text.strip():
        return 0
    return len(text.strip().split())


# ════════════════════════════════════════════════════════════════
# 1. MCQ GRADER
# ════════════════════════════════════════════════════════════════

def grade_mcq(student_answer, correct_answer, max_marks):
    """
    Grades a Multiple Choice Question.

    Logic: Binary. The student selected a letter (A/B/C/D).
    It is either correct or it isn't. No partial marks.

    Parameters:
      student_answer  — the letter the student clicked, e.g. 'B'
      correct_answer  — the correct letter stored by the teacher, e.g. 'B'
      max_marks       — points available for this question

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    # Guard: no answer submitted
    if not student_answer or not student_answer.strip():
        return 0.0, "No option selected.", False

    # Normalise both to uppercase with no surrounding spaces
    # so 'b', ' B', 'B ' all match 'B'
    submitted = student_answer.strip().upper()
    correct   = correct_answer.strip().upper()

    if submitted == correct:
        return float(max_marks), "Correct!", False
    else:
        return 0.0, f"Incorrect. The correct answer was option {correct}.", False


# ════════════════════════════════════════════════════════════════
# 2. TRUE OR FALSE GRADER
# ════════════════════════════════════════════════════════════════

def grade_tf(student_answer, correct_answer, max_marks):
    """
    Grades a True or False question.

    Logic: Binary. The student clicked True or False.
    No partial marks for a binary choice.

    The form submits 'true' or 'false' in lowercase.
    The teacher stores 'True' or 'False' with capital first letter.
    We normalise both to lowercase before comparing so capitalisation
    never causes a mismatch.

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    if not student_answer or not student_answer.strip():
        return 0.0, "No answer selected.", False

    submitted = student_answer.strip().lower()
    correct   = correct_answer.strip().lower()

    if submitted == correct:
        return float(max_marks), "Correct!", False
    else:
        return 0.0, f"Incorrect. The correct answer was {correct.capitalize()}.", False


# ════════════════════════════════════════════════════════════════
# 3. FILL IN THE BLANKS GRADER
# ════════════════════════════════════════════════════════════════

def grade_fill(student_answer, correct_answer, max_marks):
    """
    Grades a Fill in the Blanks question using fuzzy string matching.

    WHY FUZZY MATCHING?
    Students often make minor spelling errors on short answers.
    "fotosynthesis" vs "photosynthesis" — the student clearly knows
    the answer. Fuzzy matching gives them credit for this.

    WHY fuzz.ratio() AND NOT token_sort_ratio()?
    Fill-in-the-blank answers are SHORT (one word or short phrase).
    Word ORDER matters here. "carbon dioxide" and "dioxide carbon"
    are NOT equally correct. fuzz.ratio() preserves order sensitivity.

    MARKING BANDS:
    ─────────────────────────────────────────────────────────────
    Similarity >= 90%        → Full marks    (correct or tiny typo)
    Similarity 60% – 89%    → Half marks    (close, minor error)
    Similarity < 60%         → 0 marks       (wrong)
    ─────────────────────────────────────────────────────────────

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    # Guard: blank answer
    if not student_answer or not student_answer.strip():
        return 0.0, "No answer provided.", False

    # Normalise to lowercase for fair comparison
    model   = correct_answer.strip().lower()
    student = student_answer.strip().lower()

    # fuzz.ratio() returns an integer 0–100
    similarity = fuzz.ratio(student, model)

    half = percent_of(max_marks, 50)

    # ── Tier 1: Full marks ────────────────────────────────────────
    if similarity >= 90:
        return (
            float(max_marks),
            f"Correct! (Match: {similarity}%)",
            False
        )

    # ── Tier 2: Half marks ────────────────────────────────────────
    elif similarity >= 60:
        return (
            half,
            (
                f"Partially correct — your answer was close but not exact. "
                f"(Match: {similarity}%, awarded {half}/{max_marks})"
            ),
            False
        )

    # ── Tier 3: No marks ──────────────────────────────────────────
    else:
        return (
            0.0,
            (
                f"Incorrect. Expected: '{correct_answer.strip()}'. "
                f"(Match: {similarity}%)"
            ),
            False
        )


# ════════════════════════════════════════════════════════════════
# 4. SHORT ANSWER QUESTION (SAQ) GRADER
# ════════════════════════════════════════════════════════════════

def grade_saq(student_answer, correct_answer, max_marks):
    """
    Grades a Short Answer Question using four-tier fuzzy matching.

    WHY fuzz.token_sort_ratio() HERE (NOT fuzz.ratio())?
    SAQ answers are sentences, not single words. Students naturally
    rephrase and reorder words when writing. token_sort_ratio()
    sorts all words alphabetically BEFORE comparing, so:
      "plants use sunlight to make food"
      "food is made by plants using sunlight"
    ...score MUCH higher than with plain ratio(), even though
    they express the same idea. This rewards correct knowledge
    regardless of sentence structure.

    FOUR-TIER MARKING SCHEME:
    ─────────────────────────────────────────────────────────────
    Blank / < 3 chars         → 0 marks     (did not attempt)
    Similarity > 85%          → 100%         (Tier 1: Excellent)
    Similarity 50% – 85%      → 75%          (Tier 2: Partial/Close)
    Similarity 20% – 49%      → 30%          (Tier 3: Struggling)
    Similarity > 0% but < 20% → 10% or 0.5  (Tier 4: Effort mark)
      ↑ Only if student wrote more than 5 characters (genuine attempt)
    ─────────────────────────────────────────────────────────────

    THE EFFORT MARK PHILOSOPHY:
    A student who writes something — even if mostly wrong — made
    an attempt. Giving 10% (minimum 0.5 marks) for a genuine
    attempt encourages students to try rather than leave it blank.
    For a 1-mark question, 10% = 0.1, so we enforce a floor of
    0.5 to make the effort mark meaningful.

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    # ── Guard: blank or too short to be a real attempt ────────────
    if not student_answer or len(student_answer.strip()) < 3:
        return 0.0, "No answer provided.", False

    # Normalise to lowercase
    model   = correct_answer.strip().lower()
    student = student_answer.strip().lower()

    # Calculate similarity (0–100)
    similarity = fuzz.token_sort_ratio(student, model)

    # Pre-calculate tier values
    full  = float(max_marks)
    t2    = percent_of(max_marks, 75)   # 75% for Tier 2
    t3    = percent_of(max_marks, 30)   # 30% for Tier 3
    # Tier 4: 10% but enforce a minimum of 0.5 so it's meaningful
    t4    = max(percent_of(max_marks, 10), 0.5)

    # ── Tier 1: Excellent (> 85%) ─────────────────────────────────
    if similarity > 85:
        return (
            full,
            f"Excellent answer! (Match: {similarity}%)",
            False
        )

    # ── Tier 2: Partial / Close (50% – 84%) ──────────────────────
    elif similarity >= 50:
        return (
            t2,
            (
                f"Good attempt — your answer is partially correct. "
                f"You received 75% of the marks. "
                f"(Match: {similarity}%, awarded {t2}/{max_marks})"
            ),
            False
        )

    # ── Tier 3: Struggling (20% – 49%) ───────────────────────────
    elif similarity >= 20:
        return (
            t3,
            (
                f"Your answer shows some understanding but missed key points. "
                f"You received 30% of the marks. "
                f"(Match: {similarity}%, awarded {t3}/{max_marks})"
            ),
            False
        )

    # ── Tier 4: Effort mark (> 0% and < 20%, wrote > 5 chars) ────
    elif similarity > 0 and len(student_answer.strip()) > 5:
        return (
            t4,
            (
                f"Your answer did not match but you made a genuine attempt. "
                f"Effort mark awarded: {t4}/{max_marks}."
            ),
            False
        )

    # ── No marks ──────────────────────────────────────────────────
    else:
        return (
            0.0,
            "Your answer did not match the expected response.",
            False
        )


# ════════════════════════════════════════════════════════════════
# 5. PROGRAMMING CODE GRADER
# ════════════════════════════════════════════════════════════════

def grade_code(student_code, expected_output, max_marks):
    """
    Grades a Programming Code question by actually running the code.

    ══════════════════════════════════════════════════════════════
    HOW subprocess SECURITY WORKS — READ THIS CAREFULLY
    ══════════════════════════════════════════════════════════════

    When a student submits code, we do NOT run it inside Django's
    own Python process. Instead, subprocess.run() launches a
    BRAND NEW, SEPARATE Python interpreter as a child process.

    Think of it like this:
      Django server = your main school office
      Student code  = a note you pass to a separate room
      subprocess    = a locked room with a timer on the door

    The child process:
      1. Runs completely independently of Django
      2. Has a hard 2-second time limit (timeout=2)
         → If a student writes an infinite loop like while True:,
           the OS kills the process after 2 seconds. Django
           is completely unaffected and keeps running.
      3. Cannot write back to Django's memory
      4. Its output (stdout) is captured as a plain string
         which we then compare against the expected answer

    capture_output=True means:
      → stdout (print() output) is captured to result.stdout
      → stderr (error messages) is captured to result.stderr
      → Neither appears in the Django terminal or browser

    check=False means:
      → If the student's code crashes, subprocess does NOT
        raise an exception in Django. We handle it ourselves
        gracefully using result.returncode.
        returncode == 0  → code ran successfully
        returncode != 0  → code crashed (SyntaxError, etc.)

    IMPORTANT LIMITATION:
    This is safe for a local school intranet where you trust
    your students. For a public internet deployment, you would
    need Docker containers or a dedicated sandboxing service
    to prevent malicious code from accessing the file system.
    ══════════════════════════════════════════════════════════════

    THREE-TIER MARKING SCHEME:
    ─────────────────────────────────────────────────────────────
    Blank / < 5 chars              → 0 marks    (did not attempt)
    Tier 1: Runs + output correct  → 100%        (Perfect)
    Tier 2: Runs + output wrong    → 50%         (Syntax correct!)
    Tier 3: Crashes + wrote > 15   → 10%         (Effort mark)
    ─────────────────────────────────────────────────────────────

    WHY GIVE 50% FOR WRONG OUTPUT?
    If the code runs without errors, the student demonstrated they
    can write syntactically valid Python. That is a real skill
    worth half marks, even if the logic is wrong.

    WHY GIVE 10% FOR A CRASH?
    If the student wrote more than 15 characters, they genuinely
    attempted to write code. A SyntaxError on a 50-line attempt
    is very different from a blank submission.

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    # ── Guard: blank or trivially short ──────────────────────────
    if not student_code or len(student_code.strip()) < 5:
        return 0.0, "No code submitted.", False

    full    = float(max_marks)
    half    = percent_of(max_marks, 50)
    effort  = percent_of(max_marks, 10)
    exp_out = expected_output.strip()

    try:
        # ── Run the student's code in an isolated subprocess ──────
        result = subprocess.run(
            [sys.executable, '-c', student_code],
            # sys.executable uses the SAME Python that runs Django
            # (i.e. the one inside your venv). This guarantees
            # any libraries installed in the venv are available.
            # Using 'python' alone can point to a different version.
            capture_output = True,    # capture stdout and stderr
            text           = True,    # decode bytes → readable string
            timeout        = 2,       # kill after 2 seconds
            check          = False,   # don't raise on crash
        )

        # ── Tier 1: Code ran cleanly AND output is correct ────────
        if result.returncode == 0:
            actual_output = result.stdout.strip()

            if actual_output == exp_out:
                return (
                    full,
                    "Perfect! Your code ran and produced the correct output.",
                    False
                )

            # ── Tier 2: Code ran but output is wrong ──────────────
            else:
                return (
                    half,
                    (
                        f"Your code ran without errors (good syntax!) "
                        f"but produced wrong output. "
                        f"You received 50% of the marks.\n"
                        f"Expected : {exp_out}\n"
                        f"Your output: {actual_output}"
                    ),
                    False
                )

        # ── Tier 3: Code crashed with an error ────────────────────
        else:
            error_msg = result.stderr.strip()[:300]   # limit length

            # Only give effort mark if student wrote real code
            if len(student_code.strip()) > 15:
                return (
                    effort,
                    (
                        f"Your code raised an error but you made a genuine "
                        f"attempt. Effort mark awarded: {effort}/{max_marks}.\n"
                        f"Error: {error_msg}"
                    ),
                    False
                )
            else:
                return (
                    0.0,
                    f"Your code raised an error:\n{error_msg}",
                    False
                )

    # ── Timeout: infinite loop or very slow code ──────────────────
    except subprocess.TimeoutExpired:
        # Timeout counts as a crash — apply Tier 3 logic
        if len(student_code.strip()) > 15:
            return (
                effort,
                (
                    f"Your code took longer than 2 seconds (possible infinite loop). "
                    f"Effort mark awarded: {effort}/{max_marks}. "
                    f"Tip: check your loops and make sure they have an exit condition."
                ),
                False
            )
        else:
            return (
                0.0,
                "Your code timed out after 2 seconds. Check for infinite loops.",
                False
            )

    # ── Unexpected error in our own grading code ──────────────────
    except Exception as e:
        return (
            0.0,
            f"Could not execute your code. Please contact your teacher. "
            f"(Error: {str(e)[:100]})",
            False
        )


# ════════════════════════════════════════════════════════════════
# 6. LONG ESSAY QUESTION (LAQ) GRADER
# ════════════════════════════════════════════════════════════════

def grade_laq(student_answer, max_marks):
    """
    Long Essay — cannot be auto-graded.
    Always sets needs_manual_grading = True if the student
    wrote more than 10 words, so it appears in the teacher queue.
    """
    # ── Guard: blank or not enough words ─────────────────────────
    if not student_answer or word_count(student_answer) <= 10:
        return (
                0.0,
            "No meaningful essay submitted (minimum 10 words required).",
            False   # nothing to review — don't bother the teacher
        )

    # ── Meaningful attempt: 1 mark effort + flag for review ───────
    return (
        1.0,
        (
            "Essay received. Your teacher will review and "
            "assign the full marks for this question."
        ),
        True    # ← teacher MUST review this answer in Admin
    )


# ════════════════════════════════════════════════════════════════
# ROUTER — the only function views.py ever calls directly
# ════════════════════════════════════════════════════════════════

def route_and_grade(question, student_answer):
    """
    Master routing function. views.py calls ONLY this.

    Reads the question type and dispatches to the correct grader.
    This keeps views.py clean — it never needs to know the
    difference between MCQ and CODE grading logic.

    HOW TO ADD A NEW QUESTION TYPE IN THE FUTURE:
      1. Write a new grade_xxx() function above
      2. Add its TYPE constant to models.py
      3. Add one elif branch here
      views.py needs zero changes.

    Returns:
      (awarded_marks: float, feedback: str, requires_human_review: bool)
    """
    # Local import prevents circular import errors
    # (models imports nothing from grader, but grader needs models)
    from .models import Question

    q_type = question.question_type
    ans    = student_answer or ''

    # Log to terminal so you can watch grading happen in real time
    print(
        f"[GRADER] Q{question.id} "
        f"type='{q_type}' "
        f"max={question.max_marks} "
        f"answer='{ans[:40]}'"
    )

    # ── Route to correct grader ───────────────────────────────────

    if q_type == Question.TYPE_MCQ:
        marks, feedback, manual = grade_mcq(
            ans,
            question.correct_answer,
            question.max_marks
        )

    elif q_type == Question.TYPE_TF:
        marks, feedback, manual = grade_tf(
            ans,
            question.correct_answer,
            question.max_marks
        )

    elif q_type == Question.TYPE_FILL:
        marks, feedback, manual = grade_fill(
            ans,
            question.correct_answer,
            question.max_marks
        )

    elif q_type == Question.TYPE_SAQ:
        marks, feedback, manual = grade_saq(
            ans,
            question.correct_answer,
            question.max_marks
        )

    elif q_type == Question.TYPE_CODE:
        marks, feedback, manual = grade_code(
            ans,
            question.correct_answer,
            question.max_marks
        )

    elif q_type == Question.TYPE_LAQ:
        # LAQ has no correct_answer — teacher grades manually
        marks, feedback, manual = grade_laq(
            ans,
            question.max_marks
        )

    else:
        # Unknown type — fail safely, flag for teacher
        marks, feedback, manual = (
            0.0,
            f"Unknown question type '{q_type}'. Teacher will review.",
            True
        )

    # Log the result
    print(
        f"[GRADER] → awarded={marks} "
        f"manual_review={manual} "
        f"feedback='{feedback[:60]}'"
    )

    return marks, feedback, manual