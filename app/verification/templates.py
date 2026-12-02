"""Fixed message templates (no AI). Used to draft messages that staff must approve."""


def doc_request_message(applicant_name: str, doc_label: str, reason: str) -> str:
    return (
        f"Dear {applicant_name},\n\n"
        f"During verification of your admission documents we could not accept your {doc_label}. "
        f"Reason: {reason}\n\n"
        "Please submit a clear, correct copy to the admissions office at the earliest.\n\n"
        "Regards,\nAdmissions Office"
    )
