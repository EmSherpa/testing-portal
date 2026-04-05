from django.urls import path
from . import views
from . import teacher_views

urlpatterns = [
    # ── Student-facing URLs ───────────────────────────────────
    path('',        views.student_login, name='student_login'),
    path('exam/',   views.take_exam,     name='take_exam'),
    path('submit/', views.submit_exam,   name='submit_exam'),

    # ── Teacher Portal URLs ───────────────────────────────────
    path(
        'teacher/',
        teacher_views.teacher_dashboard,
        name='teacher_dashboard'
    ),
    path(
        'teacher/grading/',
        teacher_views.grading_queue,
        name='grading_queue'
    ),
    path(
        'teacher/grading/<int:answer_id>/',
        teacher_views.grade_answer,
        name='grade_answer'
    ),
    path(
        'teacher/grading/<int:answer_id>/save/',
        teacher_views.save_grade,
        name='save_grade'
    ),
]