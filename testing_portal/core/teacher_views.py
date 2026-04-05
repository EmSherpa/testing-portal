"""
core/teacher_views.py
─────────────────────
All teacher-facing views live here, completely separate from
student-facing views.py. This separation makes the codebase
easier to navigate — you always know where to look.

SECURITY MODEL:
  Every view is protected by @staff_member_required.
  This decorator checks two things before allowing access:
    1. request.user.is_authenticated  — are they logged in?
    2. request.user.is_staff          — are they a staff/superuser?

  If either check fails, Django redirects to the Admin login page.
  A student who somehow knows the /teacher/ URL cannot access it
  because their user account has is_staff=False (or doesn't exist).

  The superuser account you created with createsuperuser has
  is_staff=True automatically, so it works immediately.
"""

from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts  import render, redirect, get_object_or_404
from django.utils      import timezone
from django.db.models  import Count, Q
from django.contrib    import messages
from .models           import Result, StudentAnswer, Exam, Student


# ════════════════════════════════════════════════════════════════
# TEACHER DASHBOARD  —  /teacher/
# ════════════════════════════════════════════════════════════════

@staff_member_required
def teacher_dashboard(request):
    """
    Landing page for the teacher portal.
    Shows high-level stats and quick links.
    """

    # Total submissions
    total_results = Result.objects.count()

    # Results still waiting for LAQ grading
    pending_count = StudentAnswer.objects.filter(
        needs_manual_grading=True,
    ).values('result').distinct().count()

    # Fully graded results
    graded_count = Result.objects.filter(
        status=Result.STATUS_GRADED
    ).count()

    # Most recent 5 submissions (for the activity feed)
    recent_results = Result.objects.select_related(
        'student', 'exam'
    ).order_by('-submitted_at')[:5]

    # Exams with at least one pending LAQ
    exams_with_pending = (
        Exam.objects
        .filter(
            questions__student_answers__needs_manual_grading=True,
        )
        .distinct()
        .annotate(
            pending_answers=Count(
                'questions__student_answers',
                filter=Q(
                    questions__student_answers__needs_manual_grading=True,
                )
            )
        )
    )

    return render(request, 'core/teacher/dashboard.html', {
        'total_results'     : total_results,
        'pending_count'     : pending_count,
        'graded_count'      : graded_count,
        'recent_results'    : recent_results,
        'exams_with_pending': exams_with_pending,
    })


# ════════════════════════════════════════════════════════════════
# GRADING QUEUE  —  /teacher/grading/
# ════════════════════════════════════════════════════════════════

@staff_member_required
def grading_queue(request):
    """
    Shows a list of every StudentAnswer that:
      - is flagged needs_manual_grading = True
      - has awarded_marks = 0  (not yet graded by teacher)

    Grouped and ordered so the teacher can work through them
    one exam at a time.
    """

    pending_answers = (
        StudentAnswer.objects
        .filter(
            needs_manual_grading = True,
        )
        .select_related(
            'result',
            'result__student',
            'result__exam',
            'question',
        )
        .order_by(
            'result__exam__title',    # group by exam
            'result__student__grade', # then by grade
            'result__student__full_name',
        )
    )

    # Count for the badge
    total_pending = pending_answers.count()

    return render(request, 'core/teacher/grading_queue.html', {
        'pending_answers': pending_answers,
        'total_pending'  : total_pending,
    })


# ════════════════════════════════════════════════════════════════
# GRADE SINGLE ANSWER  —  /teacher/grading/<answer_id>/
# ════════════════════════════════════════════════════════════════

@staff_member_required
def grade_answer(request, answer_id):
    """
    Shows the full grading screen for one LAQ answer:
      - Student details
      - Exam details
      - The essay question text
      - The student's submitted essay
      - Input for the teacher to enter marks
    """

    answer   = get_object_or_404(StudentAnswer, id=answer_id)
    question = answer.question
    result   = answer.result
    student  = result.student
    exam     = result.exam

    # Find the NEXT pending answer so we can show a "Save & Next" button
    next_answer = (
        StudentAnswer.objects
        .filter(
            needs_manual_grading = True,
        )
        .exclude(id=answer_id)
        .select_related('result__student', 'result__exam')
        .order_by('result__exam__title', 'result__student__full_name')
        .first()
    )

    # How many are still left after this one?
    remaining = (
        StudentAnswer.objects
        .filter(needs_manual_grading=True)
        .exclude(id=answer_id)
        .count()
    )

    return render(request, 'core/teacher/grade_answer.html', {
        'answer'     : answer,
        'question'   : question,
        'result'     : result,
        'student'    : student,
        'exam'       : exam,
        'next_answer': next_answer,
        'remaining'  : remaining,
    })


# ════════════════════════════════════════════════════════════════
# SAVE GRADE  —  POST /teacher/grading/<answer_id>/save/
# ════════════════════════════════════════════════════════════════

@staff_member_required
def save_grade(request, answer_id):
    """
    Handles the Save Grade form submission.

    Steps:
    1. Validate the submitted marks (must be 0 to max_marks).
    2. Update StudentAnswer.awarded_marks.
    3. Set needs_manual_grading = False (no longer pending).
    4. Recalculate Result.score by summing ALL answer rows.
    5. Update Result.status — if no more pending LAQs, mark GRADED.
    6. Redirect to next pending answer (or queue if none left).
    """

    if request.method != 'POST':
        return redirect('grading_queue')

    answer   = get_object_or_404(StudentAnswer, id=answer_id)
    question = answer.question
    result   = answer.result

    # ── Read and validate the submitted marks ─────────────────────
    try:
        submitted_marks = float(request.POST.get('awarded_marks', 0))
    except (ValueError, TypeError):
        messages.error(request, "Invalid marks entered. Please enter a number.")
        return redirect('grade_answer', answer_id=answer_id)

    max_m = float(question.max_marks)

    # Clamp: marks cannot be negative or exceed max_marks
    if submitted_marks < 0 or submitted_marks > max_m:
        messages.error(
            request,
            f"Marks must be between 0 and {max_m}. You entered {submitted_marks}."
        )
        return redirect('grade_answer', answer_id=answer_id)

    # ── Save the teacher's marks on this answer ───────────────────
    answer.awarded_marks        = round(submitted_marks, 1)
    answer.needs_manual_grading = False   # ← no longer pending
    answer.grading_feedback     = (
        f"Manually graded by teacher. "
        f"Awarded: {submitted_marks}/{max_m}"
    )
    answer.save()

    # ── Recalculate the total Result score ────────────────────────
    # We sum ALL answers for this result — not just the LAQ —
    # because auto-graded marks are already stored on the other rows.
    all_answers   = result.answers.all()
    new_total     = sum(float(a.awarded_marks) for a in all_answers)
    result.score  = round(new_total, 2)

    # ── Update status: GRADED if no more pending LAQs ─────────────
    still_pending = all_answers.filter(
        needs_manual_grading = True,
        awarded_marks        = 0,
    ).exists()

    result.status = (
        Result.STATUS_PENDING
        if still_pending
        else Result.STATUS_GRADED
    )
    result.save()

    # ── Find the next pending answer to grade ─────────────────────
    next_answer = (
        StudentAnswer.objects
        .filter(needs_manual_grading=True)
        .select_related('result__student', 'result__exam')
        .order_by('result__exam__title', 'result__student__full_name')
        .first()
    )

    # ── Success message ───────────────────────────────────────────
    messages.success(
        request,
        f"Grade saved for {result.student.full_name}: "
        f"{submitted_marks}/{max_m} marks. "
        f"New total: {result.score}/{result.exam.total_marks()}"
    )

    # ── Redirect to next answer or back to queue ──────────────────
    if next_answer:
        return redirect('grade_answer', answer_id=next_answer.id)
    else:
        messages.success(
            request,
            "🎉 All essays graded! The queue is now empty."
        )
        return redirect('grading_queue')