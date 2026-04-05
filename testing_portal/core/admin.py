from django.contrib    import admin
from django.utils.html import format_html
from .models import Student, Exam, Question, Result, StudentAnswer


# ════════════════════════════════════════════════════════════════
# QUESTION INLINE — inside Exam edit page
# ════════════════════════════════════════════════════════════════

class QuestionInline(admin.StackedInline):
    model  = Question
    extra  = 3
    fields = [
        'question_type', 'text', 'max_marks',
        'option_a', 'option_b', 'option_c', 'option_d',
        'correct_answer',
    ]

    class Media:
        js = ('admin/js/question_type_toggle.js',)


# ════════════════════════════════════════════════════════════════
# EXAM ADMIN
# ════════════════════════════════════════════════════════════════

@admin.register(Exam)
class ExamAdmin(admin.ModelAdmin):
    inlines      = [QuestionInline]
    list_display = [
        'title', 'grade', 'duration_minutes',
        'is_published', 'show_result_immediately',
        'show_feedback_to_student', 'total_marks'
    ]
    list_filter   = ['grade', 'is_published']
    list_editable = [
        'is_published',
        'show_result_immediately',
        'show_feedback_to_student',
    ]
    search_fields = ['title']

    fieldsets = [
        ('Basic Info', {
            'fields': ['title', 'grade', 'duration_minutes', 'is_published']
        }),
        ('Result Display Settings', {
            'description': (
                'Control what students see after submitting.'
            ),
            'fields': [
                'show_result_immediately',
                'show_feedback_to_student'
            ],
        }),
    ]

    def total_marks(self, obj):
        return f"{obj.total_marks()} marks"
    total_marks.short_description = 'Total Marks'


# ════════════════════════════════════════════════════════════════
# STUDENT ADMIN
# ════════════════════════════════════════════════════════════════

@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display  = ['roll_number', 'full_name', 'grade', 'is_active']
    list_filter   = ['grade', 'is_active']
    search_fields = ['roll_number', 'full_name']
    list_editable = ['is_active']


# ════════════════════════════════════════════════════════════════
# STUDENT ANSWER INLINE — inside Result edit page
# ════════════════════════════════════════════════════════════════

class StudentAnswerInline(admin.StackedInline):
    model           = StudentAnswer
    extra           = 0
    can_delete      = False
    readonly_fields = ['question', 'answer_text', 'grading_feedback',
                       'needs_manual_grading']
    fields          = ['question', 'answer_text', 'awarded_marks',
                       'grading_feedback', 'needs_manual_grading']
    verbose_name_plural = (
        'Student Answers — edit "Awarded marks" for essay questions, '
        'then click Save. The total score updates automatically.'
    )

    def has_add_permission(self, request, obj=None):
        return False


# ════════════════════════════════════════════════════════════════
# RESULT ADMIN
# ════════════════════════════════════════════════════════════════
@admin.register(Result)
class ResultAdmin(admin.ModelAdmin):
    inlines       = [StudentAnswerInline]
    list_display  = [
        'student', 'exam', 'formatted_score',
        'cheat_flags', 'status', 'submitted_at'
    ]
    list_filter   = ['status', 'exam', 'exam__grade']
    search_fields = ['student__full_name', 'student__roll_number']
    readonly_fields = [
        'student', 'exam', 'cheat_flags', 'submitted_at'
    ]
    fields = [
        'student', 'exam', 'score', 'status',
        'cheat_flags', 'submitted_at'
    ]

    def formatted_score(self, obj):
        total   = obj.exam.total_marks()
        pct     = (float(obj.score) / total * 100) if total > 0 else 0
        color   = '#2f855a' if pct >= 50 else '#c53030'
        pct_str = f"{pct:.1f}%"
        return format_html(
            '<strong style="color:{}">{} / {} ({})</strong>',
            color, obj.score, total, pct_str
        )
    formatted_score.short_description = 'Score'

    def save_model(self, request, obj, form, change):
        """
        Called when the teacher clicks Save on a Result page.
        We save the Result first, then recalculate the total
        score by summing all StudentAnswer.awarded_marks rows.
        Finally we check if any LAQ is still pending and update
        the status accordingly.
        """
        # Save the Result row itself first
        super().save_model(request, obj, form, change)

        # Recalculate total from all answer rows
        self._recalculate_score(obj)

    def save_formset(self, request, form, formset, change):
        """
        Called after all inline StudentAnswer rows are saved.
        This fires AFTER save_model, so all the new awarded_marks
        values are already written to the database by the time
        this runs — making it the correct place to recalculate.
        """
        # Save all inline rows first
        formset.save()

        # Now recalculate the parent Result's score
        if formset.instance and isinstance(formset.instance, Result):
            self._recalculate_score(formset.instance)

    def _recalculate_score(self, result):
        """
        Sums all StudentAnswer.awarded_marks for this Result,
        updates Result.score, and auto-updates Result.status:
          - If no LAQ answers still need manual grading → GRADED
          - If any LAQ still pending (awarded_marks == 0 AND
            needs_manual_grading == True) → PENDING
        """
        answers = result.answers.all()

        # Sum every awarded_marks value
        new_score = sum(
            float(a.awarded_marks) for a in answers
        )

        # Check if any LAQ answer is still unreviewed
        # (needs_manual_grading=True AND marks still at 0)
        still_pending = answers.filter(
            needs_manual_grading = True,
            awarded_marks        = 0,
        ).exists()

        result.score  = round(new_score, 2)
        result.status = (
            Result.STATUS_PENDING
            if still_pending
            else Result.STATUS_GRADED
        )
        result.save()