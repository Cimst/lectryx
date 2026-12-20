from django.contrib import admin

from lms.models import (
    AcademicRequest,
    AssignmentSubmission,
    Attendance,
    AttendanceAuditLog,
    AttendanceSession,
    CampusCommunity,
    CampusFeedPost,
    ChatMessage,
    ClassAssignment,
    ClassroomComment,
    ClassroomPoll,
    ClassroomPost,
    CommunityPost,
    Course,
    CourseCPMK,
    CourseGrade,
    CourseSessionPlan,
    CPLOutcome,
    Faculty,
    Flashcard,
    GuidanceLog,
    IssuedDocument,
    KRSPlan,
    LecturerEvaluation,
    LibraryBook,
    LibraryLoan,
    MaterialProgress,
    MBKMApplication,
    Notification,
    PollVote,
    Quiz,
    QuizAttempt,
    QuizQuestion,
    Semester,
    SKPIActivity,
    StudentProfile,
    StudyProgram,
    StudyTeam,
    SystemAuditLog,
    Task,
    TeamSubtask,
    ThesisProject,
    TuitionBill,
    VaultItem,
)


@admin.action(description="Arsipkan semester terpilih (Mode Read-Only)")
def archive_selected_semesters(modeladmin, request, queryset):
    queryset.update(is_archived=True, is_active=False)


@admin.register(Semester)
class SemesterAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "is_archived", "created_at")
    list_filter = ("is_active", "is_archived")
    search_fields = ("name",)
    actions = [archive_selected_semesters]


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "semester", "lecturer", "lecturer_name", "credits", "room", "schedule_day", "schedule_time")
    list_filter = ("semester", "schedule_day", "lecturer")
    search_fields = ("code", "name", "lecturer_name", "lecturer__username", "lecturer__first_name")
    filter_horizontal = ("students",)


@admin.register(AttendanceSession)
class AttendanceSessionAdmin(admin.ModelAdmin):
    list_display = ("course", "meeting_no", "opened_by", "is_active", "token_ttl_seconds", "opened_at", "closed_at")
    list_filter = ("is_active", "course")
    search_fields = ("course__code", "course__name", "opened_by__username")


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    list_display = ("student", "course", "meeting_no", "status", "checked_in_via", "is_suspicious", "ip_address", "checked_at")
    list_filter = ("course", "status", "checked_in_via", "is_suspicious")
    search_fields = ("student__username", "student__first_name", "course__code", "course__name", "ip_address")


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "nim", "program_study")
    list_filter = ("role",)
    search_fields = ("user__username", "user__first_name", "nim", "program_study")


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("title", "student", "course", "source", "status", "due_date")
    list_filter = ("source", "status", "course")
    search_fields = ("title", "student__username")


@admin.register(VaultItem)
class VaultItemAdmin(admin.ModelAdmin):
    list_display = ("title", "course", "meeting_no", "item_type", "tags", "created_at")
    list_filter = ("course", "item_type")
    search_fields = ("title", "tags", "markdown_content")


@admin.register(StudyTeam)
class StudyTeamAdmin(admin.ModelAdmin):
    list_display = ("name", "semester", "course", "created_by", "created_at")
    filter_horizontal = ("members",)


@admin.register(TeamSubtask)
class TeamSubtaskAdmin(admin.ModelAdmin):
    list_display = ("title", "team", "pic", "due_date", "weight", "is_done")
    list_filter = ("is_done", "team")


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "category", "is_read", "created_at")
    list_filter = ("category", "is_read")


@admin.register(AttendanceAuditLog)
class AttendanceAuditLogAdmin(admin.ModelAdmin):
    list_display = ("course", "meeting_no", "student", "old_status", "new_status", "changed_by", "reason", "created_at")
    list_filter = ("course", "new_status")
    search_fields = ("student__username", "changed_by__username", "course__code", "reason")
    readonly_fields = ("attendance", "student", "course", "meeting_no", "changed_by", "old_status", "new_status", "reason", "created_at")


@admin.register(LecturerEvaluation)
class LecturerEvaluationAdmin(admin.ModelAdmin):
    list_display = ("course", "rating", "updated_at")
    list_filter = ("course", "rating")
    exclude = ("student",)  # jaga anonimitas mahasiswa di tampilan admin EDOM


@admin.register(AcademicRequest)
class AcademicRequestAdmin(admin.ModelAdmin):
    list_display = ("subject", "user", "req_type", "course", "meeting_no", "status", "created_at")
    list_filter = ("req_type", "status", "course")


admin.site.register(ClassroomPost)
admin.site.register(ClassroomComment)
admin.site.register(ClassroomPoll)
admin.site.register(PollVote)
admin.site.register(ChatMessage)
admin.site.register(Flashcard)
admin.site.register(KRSPlan)
admin.site.register(CourseGrade)
admin.site.register(TuitionBill)
admin.site.register(ThesisProject)
admin.site.register(GuidanceLog)
admin.site.register(CourseSessionPlan)
admin.site.register(ClassAssignment)
admin.site.register(AssignmentSubmission)
admin.site.register(Quiz)
admin.site.register(QuizQuestion)
admin.site.register(QuizAttempt)
admin.site.register(MaterialProgress)
admin.site.register(CampusFeedPost)
admin.site.register(Faculty)
admin.site.register(StudyProgram)
admin.site.register(IssuedDocument)
admin.site.register(CampusCommunity)
admin.site.register(CommunityPost)
admin.site.register(CPLOutcome)
admin.site.register(CourseCPMK)
admin.site.register(MBKMApplication)
admin.site.register(SKPIActivity)
admin.site.register(LibraryBook)
admin.site.register(LibraryLoan)
admin.site.register(SystemAuditLog)
