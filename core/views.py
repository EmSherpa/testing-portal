from django.shortcuts import render, redirect, get_object_or_404
from django.db        import transaction
from .models          import Student, Exam, Question, Result, StudentAnswer
from .grader          import route_and_grade


# ════════════════════════════════════════════════════════════════
# STUDENT LOGIN
# ════════════════════════════════════════════════════════════════

def student_login(request):
    """
    GET  → Show the login form.
    POST → Validate grade + roll number, find a published exam,
           store IDs in session, redirect to exam page.
    """
    if request.method == 'POST':
        grade       = request.POST.get('grade', '').strip()
        roll_number = request.POST.get('roll_number', '').strip()

        # ── Validate student ──────────────────────────────────────
        try:
            student = Student.objects.get(
                roll_number = roll_number,
                grade       = int(grade),
                is_active   = True,
            )
        except (Student.DoesNotExist, ValueError):
            return render(request, 'core/login.html', {
                'error': 'No active student found with that Grade and Roll Number.'
            })

        # ── Find published exam for this grade ────────────────────
        exam = Exam.objects.filter(
            grade        = int(grade),
            is_published = True,
        ).first()

        if not exam:
            return render(request, 'core/login.html', {
                'error': 'No published exam is available for your grade right now.'
            })

        # ── Block re-submission ───────────────────────────────────
        if Result.objects.filter(student=student, exam=exam).exists():
            return render(request, 'core/login.html', {
                'error': 'You have already submitted this exam. '
                         'See your teacher for your result.'
            })

        # ── Store in session and proceed ──────────────────────────
        request.session['student_id'] = student.id
        request.session['exam_id']    = exam.id
        return redirect('take_exam')

    return render(request, 'core/login.html')


# ════════════════════════════════════════════════════════════════
# TAKE EXAM
# ════════════════════════════════════════════════════════════════

def take_exam(request):
    """
    Renders the exam page. Guards against direct URL access
    without a valid session.
    """
    student_id = request.session.get('student_id')
    exam_id    = request.session.get('exam_id')

    if not student_id or not exam_id:
        return redirect('student_login')

    student   = get_object_or_404(Student, id=student_id)
    exam      = get_object_or_404(Exam,    id=exam_id)
    questions = list(exam.questions.all())

    return render(request, 'core/exam.html', {
        'student'  : student,
        'exam'     : exam,
        'questions': questions,
    })


# ════════════════════════════════════════════════════════════════
# SUBMIT EXAM  ←  the grading engine lives here
# ════════════════════════════════════════════════════════════════

def submit_exam(request):
    """
    POST handler for exam submission.

    Flow:
    1.  Validate session is still alive.
    2.  Guard against double submission.
    3.  Create the Result row (score=0, status=pending).
    4.  Loop every question:
          a. Read the student's answer from POST data.
          b. Call route_and_grade() — one clean call, no if/else here.
          c. Save a StudentAnswer row with the result.
          d. Accumulate total marks.
          e. If any question needs manual grading, set a flag.
    5.  Update Result.score and Result.status.
    6.  Clear session.
    7.  Redirect based on exam's show_result_immediately setting.
    """
    if request.method != 'POST':
        return redirect('student_login')

    student_id = request.session.get('student_id')
    exam_id    = request.session.get('exam_id')

    if not student_id or not exam_id:
        return redirect('student_login')

    student = get_object_or_404(Student, id=student_id)
    exam    = get_object_or_404(Exam,    id=exam_id)

    # ── Double submission guard ───────────────────────────────────
    if Result.objects.filter(student=student, exam=exam).exists():
        return redirect('student_login')

    # ── Read cheat count from hidden form field ───────────────────
    try:
        cheat_flags = int(request.POST.get('cheat_count', 0))
    except ValueError:
        cheat_flags = 0

    # ════════════════════════════════════════════════════════════
    # Use a database transaction so that if anything crashes
    # mid-loop, NO partial data is saved. Either the entire
    # submission saves cleanly or nothing saves at all.
    # ════════════════════════════════════════════════════════════
    with transaction.atomic():

        # ── Create the Result row (score updated at the end) ──────
        result = Result.objects.create(
            student     = student,
            exam        = exam,
            score       = 0,
            cheat_flags = cheat_flags,
            status      = Result.STATUS_PENDING,
        )

        total_awarded    = 0.0
        has_pending_laq  = False   # flips True if any LAQ found

        # ── Grade every question ──────────────────────────────────
        for question in exam.questions.all():

            # Read what the student submitted for this question.
            # The form field name is "q_<question_id>" in the template.
            student_answer = request.POST.get(
                f'q_{question.id}', ''
            ).strip()

            # ── Route to the correct grader ───────────────────────
            # route_and_grade() returns three values:
            #   awarded_marks        — float, marks earned
            #   feedback             — str, shown to student
            #   needs_manual_grading — bool, True only for LAQ
            awarded_marks, feedback, needs_manual = route_and_grade(
                question,
                student_answer
            )

            # Debug — you will see this in your terminal on submission
            print(
                f"[SUBMIT] Q{question.id} "
                f"type={question.question_type} "
                f"awarded={awarded_marks} "
                f"needs_manual={needs_manual} "
                f"feedback={feedback[:40]}"
            )

            # ── Save this question's answer row ───────────────────
            StudentAnswer.objects.create(
                result               = result,
                question             = question,
                answer_text          = student_answer,
                awarded_marks        = awarded_marks,
                grading_feedback     = feedback,
                needs_manual_grading = bool(needs_manual),
            )

            total_awarded += awarded_marks

            if needs_manual:
                has_pending_laq = True

            # ── Accumulate score ──────────────────────────────────
            total_awarded += awarded_marks

            # ── Track if any LAQ needs teacher review ─────────────
            if needs_manual:
                has_pending_laq = True

        # ── Update Result with final values ──────────────────────
        result.score  = round(total_awarded, 2)
        result.status = (
            Result.STATUS_PENDING
            if has_pending_laq
            else Result.STATUS_GRADED
        )
        result.save()

    # ── Clear session — prevents back-button resubmission ────────
    request.session.flush()

    # ── Decide what the student sees next ─────────────────────────
    if exam.show_result_immediately:

        total      = exam.total_marks()
        percentage = round((total_awarded / total * 100), 1) if total > 0 else 0

        # Build enriched answer list for the result template
        raw_answers      = StudentAnswer.objects.filter(
                               result=result
                           ).select_related('question').order_by('id')
        enriched_answers = []

        for ans in raw_answers:
            q              = ans.question
            display_answer = ans.answer_text

            # For MCQ replace the letter with the full option text
            if q.question_type == Question.TYPE_MCQ:
                option_map = {
                    'A': q.option_a, 'B': q.option_b,
                    'C': q.option_c, 'D': q.option_d,
                }
                letter = ans.answer_text.strip().upper()
                if letter in option_map and option_map[letter]:
                    display_answer = f"{letter}. {option_map[letter]}"
                elif not letter:
                    display_answer = None

            enriched_answers.append({
                'question'            : q,
                'answer_text'         : display_answer,
                'awarded_marks'       : ans.awarded_marks,
                'grading_feedback'    : ans.grading_feedback,
                'needs_manual_grading': ans.needs_manual_grading,
            })

        return render(request, 'core/result.html', {
            'student'         : student,
            'exam'            : exam,
            'result'          : result,
            'total'           : total,
            'percentage'      : percentage,
            'answers'         : enriched_answers,
            'show_feedback'   : exam.show_feedback_to_student,
            'has_pending_laq' : has_pending_laq,
        })

    else:
        return render(request, 'core/pending.html', {
            'student': student,
            'exam'   : exam,
        })