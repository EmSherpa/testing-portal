from django.db import models


# ── Grade choices shared across models ──────────────────────────
GRADE_CHOICES = [
    (4,  'Grade 4'),
    (5,  'Grade 5'),
    (6,  'Grade 6'),
    (7,  'Grade 7'),
    (8,  'Grade 8'),
    (9,  'Grade 9'),
    (10, 'Grade 10'),
]


class Student(models.Model):
    roll_number = models.CharField(max_length=20, unique=True)
    full_name   = models.CharField(max_length=100)
    grade       = models.IntegerField(choices=GRADE_CHOICES)
    is_active   = models.BooleanField(default=True)

    def __str__(self):
        return f"[Grade {self.grade}] {self.roll_number} — {self.full_name}"


class Exam(models.Model):
    title            = models.CharField(max_length=200)
    grade            = models.IntegerField(choices=GRADE_CHOICES)
    is_published     = models.BooleanField(default=False)
    duration_minutes = models.IntegerField(default=30)

    show_result_immediately  = models.BooleanField(
        default=True,
        help_text="If ON, students see their score right after submitting."
    )
    show_feedback_to_student = models.BooleanField(
        default=False,
        help_text="If ON, students see per-question feedback on the result page."
    )

    def __str__(self):
        return f"{self.title} (Grade {self.grade})"

    def total_marks(self):
        return sum(q.max_marks for q in self.questions.all())


class Question(models.Model):

    # ── Question type choices ────────────────────────────────────
    TYPE_MCQ  = 'mcq'
    TYPE_TF   = 'tf'
    TYPE_FILL = 'fill'
    TYPE_SAQ  = 'saq'
    TYPE_LAQ  = 'laq'
    TYPE_CODE = 'code'

    TYPE_CHOICES = [
        (TYPE_MCQ,  'Multiple Choice (MCQ)'),
        (TYPE_TF,   'True or False (T/F)'),
        (TYPE_FILL, 'Fill in the Blanks (FILL)'),
        (TYPE_SAQ,  'Short Answer (SAQ)'),
        (TYPE_LAQ,  'Long Essay (LAQ)'),
        (TYPE_CODE, 'Programming Code (CODE)'),
    ]

    # MCQ answer choices (used only for MCQ type)
    ANSWER_CHOICES = [
        ('A', 'Option A'),
        ('B', 'Option B'),
        ('C', 'Option C'),
        ('D', 'Option D'),
    ]

    exam          = models.ForeignKey(
                        Exam,
                        on_delete=models.CASCADE,
                        related_name='questions'
                    )
    question_type = models.CharField(
                        max_length=10,
                        choices=TYPE_CHOICES,
                        default=TYPE_MCQ
                    )
    text          = models.TextField(
                        help_text="The question text shown to students."
                    )
    max_marks     = models.PositiveIntegerField(
                        default=1,
                        help_text="Maximum marks awarded for a correct answer."
                    )

    # ── MCQ-only fields — blank/null for all other types ─────────
    # Why blank=True, null=True: SAQ/LAQ/CODE questions have no
    # options. Making these optional prevents Django from
    # complaining when you save a non-MCQ question without them.
    option_a = models.CharField(max_length=300, blank=True, null=True)
    option_b = models.CharField(max_length=300, blank=True, null=True)
    option_c = models.CharField(max_length=300, blank=True, null=True)
    option_d = models.CharField(max_length=300, blank=True, null=True)

    # ── Answer / marking fields ───────────────────────────────────
    # MCQ:  store 'A', 'B', 'C', or 'D'
    # SAQ:  store the model answer string for fuzzy matching
    # LAQ:  leave blank — teacher grades manually
    # CODE: store the exact expected stdout output
    correct_answer = models.TextField(
                         blank=True,
                         help_text=(
                             "MCQ: A/B/C/D. "
                             "SAQ: model answer for fuzzy match. "
                             "CODE: expected printed output. "
                             "LAQ: leave blank."
                         )
                     )

    def __str__(self):
        return f"[{self.get_question_type_display()}] {self.text[:60]}..."

    def is_auto_graded(self):
        """LAQ requires manual grading. Everything else is automatic."""
        return self.question_type != self.TYPE_LAQ
    
    def is_mcq(self):
        return self.question_type == self.TYPE_MCQ

    @property
    def option_pairs(self):
        """Returns MCQ options as (letter, text) pairs for template looping."""
        return [
            ('A', self.option_a),
            ('B', self.option_b),
            ('C', self.option_c),
            ('D', self.option_d),
        ]


class Result(models.Model):

    STATUS_PENDING  = 'pending'
    STATUS_GRADED   = 'graded'
    STATUS_CHOICES  = [
        (STATUS_PENDING, 'Pending Review'),   # has LAQ answers waiting
        (STATUS_GRADED,  'Fully Graded'),
    ]

    student      = models.ForeignKey(Student, on_delete=models.CASCADE)
    exam         = models.ForeignKey(Exam,    on_delete=models.CASCADE)
    score        = models.DecimalField(max_digits=6, decimal_places=2, default=0)
    submitted_at = models.DateTimeField(auto_now_add=True)
    cheat_flags  = models.IntegerField(default=0)
    status       = models.CharField(
                       max_length=10,
                       choices=STATUS_CHOICES,
                       default=STATUS_PENDING
                   )

    class Meta:
        unique_together = ('student', 'exam')

    def __str__(self):
        return (
            f"{self.student.full_name} | {self.exam.title} "
            f"| Score: {self.score} | {self.get_status_display()}"
        )


class StudentAnswer(models.Model):
    """
    One row per question per student submission.
    For LAQ: awarded_marks starts at 0 and teacher updates it in Admin.
    needs_manual_grading flags LAQ answers for the teacher's attention.
    """
    result               = models.ForeignKey(
                               Result,
                               on_delete=models.CASCADE,
                               related_name='answers'
                           )
    question             = models.ForeignKey(
                               Question,
                               on_delete=models.CASCADE,
                               related_name='student_answers'
                           )
    answer_text          = models.TextField(blank=True)
    awarded_marks        = models.DecimalField(
                               max_digits=5,
                               decimal_places=2,
                               default=0
                           )
    grading_feedback     = models.TextField(
                               blank=True,
                               help_text="Auto-generated feedback shown to student."
                           )
    needs_manual_grading = models.BooleanField(
                               default=False,
                               help_text="True for LAQ answers awaiting teacher review."
                           )

    def __str__(self):
        return (
            f"{self.result.student.full_name} | "
            f"Q{self.question.id} [{self.question.get_question_type_display()}] | "
            f"{self.awarded_marks}/{self.question.max_marks}"
        )