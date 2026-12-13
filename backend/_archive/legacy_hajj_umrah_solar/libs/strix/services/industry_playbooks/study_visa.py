"""
Default Study Visa bot playbook — Phase 1 MVP.

Includes platform training instructions, qualification questions, and country-wise
study visa knowledge (Pakistan market); tenants override via ``tenant_settings.sales_script``.
"""

from __future__ import annotations

from typing import Any, Dict, List

# ---------------------------------------------------------------------------
# Universal lead qualification questions (Part 1 — knowledge base)
# ---------------------------------------------------------------------------

QUALIFICATION_QUESTIONS: List[Dict[str, Any]] = [
    {
        "field_key": "contact_name",
        "section": "basic_information",
        "order": 1,
        "question_text": "What is your full name?",
        "field_type": "string",
        "required": True,
    },
    {
        "field_key": "target_country",
        "section": "basic_information",
        "order": 2,
        "question_text": "Which country are you interested in studying in?",
        "field_type": "enum",
        "options": [
            "UK",
            "Australia",
            "USA",
            "Germany",
            "Italy",
            "Denmark",
            "Finland",
            "Sweden",
            "Turkey",
            "Malaysia",
            "China",
            "Other",
        ],
        "required": True,
    },
    {
        "field_key": "current_education",
        "section": "basic_information",
        "order": 3,
        "question_text": "What is your last completed qualification?",
        "field_type": "enum",
        "options": ["Matric", "Intermediate", "Bachelor Degree", "Master Degree"],
        "required": True,
    },
    {
        "field_key": "last_qualification_marks",
        "section": "basic_information",
        "order": 4,
        "question_text": "What percentage / CGPA did you obtain?",
        "field_type": "string",
        "required": True,
    },
    {
        "field_key": "qualification_year",
        "section": "basic_information",
        "order": 5,
        "question_text": "What year did you complete your last qualification?",
        "field_type": "number",
        "required": True,
    },
    {
        "field_key": "english_test_type",
        "section": "language_test",
        "order": 6,
        "question_text": "Have you taken any English proficiency test?",
        "field_type": "enum",
        "options": ["IELTS", "PTE", "Duolingo", "TOEFL", "Not yet"],
        "required": True,
    },
    {
        "field_key": "english_test_score",
        "section": "language_test",
        "order": 7,
        "question_text": "What is your score? (Ask only if a test has already been taken.)",
        "field_type": "string",
        "required": False,
    },
    {
        "field_key": "can_arrange_financial_proof",
        "section": "financial_qualification",
        "order": 8,
        "question_text": (
            "For your selected country, visa authorities may require financial proof. "
            "Can you arrange the required bank statement amount? (Amount varies by country.)"
        ),
        "field_type": "enum",
        "options": ["Yes", "No", "Not sure"],
        "required": True,
    },
]

# ---------------------------------------------------------------------------
# Country-wise study visa knowledge (Part 2 — knowledge base)
# ---------------------------------------------------------------------------

COUNTRY_PROFILES: Dict[str, Dict[str, Any]] = {
    "UK": {
        "country_key": "UK",
        "display_name": "United Kingdom",
        "intakes": [
            "September (Main Intake)",
            "January Intake",
            "May Intake (Limited universities)",
        ],
        "eligibility": [
            "Intermediate → Foundation / Undergraduate",
            "Bachelor Degree → Masters",
            "Minimum 50–60% academic score preferred",
            "IELTS usually 6.0 – 6.5",
            "Study gap accepted if justified",
        ],
        "documents_required": [
            "Passport",
            "Academic transcripts",
            "Degree certificates",
            "IELTS / PTE result",
            "Statement of Purpose (SOP)",
            "Recommendation Letters (optional)",
            "CV",
            "Experience Letter (if applicable)",
            "Sponsor documents",
            "Bank statement",
            "TB test certificate",
        ],
        "application_process": [
            "University shortlisting",
            "Submit university application",
            "Receive conditional offer letter",
            "Pay tuition deposit",
            "Receive CAS letter",
            "Apply student visa",
            "Biometrics appointment",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition fee deposit plus living expenses approximately £13,000+",
            "amount_local": "£13,000+ living expenses plus tuition deposit",
            "pkr_display": "PKR 45–55 Lakh",
            "pkr_min": 4_500_000,
            "pkr_max": 5_500_000,
            "ask_prompt": "Can you arrange approximately PKR 45–55 Lakh financial proof?",
        },
        "additional_info": [
            "CAS letter mandatory",
            "Credibility interview possible",
            "Part-time work allowed",
            "Dependents rules vary with course level",
        ],
    },
    "Australia": {
        "country_key": "Australia",
        "display_name": "Australia",
        "intakes": ["February", "July", "November (limited)"],
        "eligibility": [
            "Intermediate → Undergraduate",
            "Bachelor → Masters",
            "IELTS/PTE usually required",
            "Minimum 55–60% academics preferred",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "IELTS / PTE",
            "Genuine Student Statement (GS)",
            "SOP",
            "Financial documents",
            "Sponsor documents",
            "Experience letters",
            "Medical examination",
            "Police clearance sometimes required",
        ],
        "application_process": [
            "University selection",
            "Submit application",
            "Receive offer letter",
            "Pay tuition fee",
            "Receive COE",
            "Apply subclass 500 visa",
            "Medical exam",
            "Biometrics",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition fees plus living expenses",
            "amount_local": "Tuition fees and living expenses combined",
            "pkr_display": "PKR 55–70 Lakh",
            "pkr_min": 5_500_000,
            "pkr_max": 7_000_000,
            "ask_prompt": "Can you arrange approximately PKR 55–70 Lakh financial proof?",
        },
        "additional_info": [
            "Genuine Student Statement important",
            "Part-time work allowed",
            "Spouse dependent options available",
        ],
    },
    "USA": {
        "country_key": "USA",
        "display_name": "United States",
        "intakes": [
            "Fall (Main Intake)",
            "Spring Intake",
            "Summer Intake (limited)",
        ],
        "eligibility": [
            "Strong academic background preferred",
            "Bachelor → Masters",
            "Intermediate → Undergraduate",
            "TOEFL / IELTS / Duolingo accepted",
            "GRE / GMAT sometimes required",
        ],
        "documents_required": [
            "Passport",
            "Academic transcripts",
            "TOEFL / IELTS",
            "SOP",
            "Recommendation letters",
            "Resume",
            "Financial affidavit",
            "Bank statement",
            "I-20 documents",
        ],
        "application_process": [
            "University application",
            "Receive admission letter",
            "Receive I-20 form",
            "Pay SEVIS fee",
            "Complete DS-160",
            "Book embassy interview",
            "Visa interview",
            "F1 visa approval",
        ],
        "financial_requirement": {
            "summary": "Full tuition and living costs for at least one academic year",
            "amount_local": "Varies by university and location",
            "pkr_display": "PKR 70 Lakh – 1.5 Crore",
            "pkr_min": 7_000_000,
            "pkr_max": 15_000_000,
            "ask_prompt": "Can you arrange approximately PKR 70 Lakh to 1.5 Crore financial proof?",
        },
        "additional_info": [
            "Embassy interview very important",
            "Scholarships available",
            "Strong refusal checking done",
            "SEVIS fee mandatory",
        ],
    },
    "Germany": {
        "country_key": "Germany",
        "display_name": "Germany",
        "intakes": ["Winter Intake (October)", "Summer Intake (April)"],
        "eligibility": [
            "Bachelor → Masters",
            "Good academic profile preferred",
            "IELTS accepted for English programs",
            "German language sometimes required",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "IELTS/German language certificate",
            "SOP",
            "APS Certificate",
            "Blocked Account",
            "CV",
            "Health insurance",
        ],
        "application_process": [
            "University application",
            "Receive admission letter",
            "APS verification",
            "Open blocked account",
            "Embassy appointment",
            "Visa interview",
        ],
        "financial_requirement": {
            "summary": "Blocked account required — approximately €12,000",
            "amount_local": "€12,000 blocked account",
            "pkr_display": "PKR 40–45 Lakh",
            "pkr_min": 4_000_000,
            "pkr_max": 4_500_000,
            "ask_prompt": "Can you arrange approximately PKR 40–45 Lakh financial proof?",
        },
        "additional_info": [
            "Public universities often free tuition",
            "APS mandatory for many applicants",
            "Health insurance compulsory",
        ],
    },
    "Italy": {
        "country_key": "Italy",
        "display_name": "Italy",
        "intakes": ["September (Main Intake)"],
        "eligibility": [
            "Intermediate/Bachelor accepted",
            "IELTS sometimes waived",
            "Scholarship options available",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "SOP",
            "Financial documents",
            "University documents",
            "Visa documents",
        ],
        "application_process": [
            "University application",
            "Admission offer",
            "Pre-enrollment process",
            "Scholarship process if applicable",
            "Embassy visa application",
        ],
        "financial_requirement": {
            "summary": "Tuition and living costs for study period",
            "amount_local": "Lower tuition than UK/USA",
            "pkr_display": "PKR 20–30 Lakh",
            "pkr_min": 2_000_000,
            "pkr_max": 3_000_000,
            "ask_prompt": "Can you arrange approximately PKR 20–30 Lakh financial proof?",
        },
        "additional_info": [
            "DSU scholarship popular",
            "Lower tuition than UK/USA",
        ],
    },
    "Denmark": {
        "country_key": "Denmark",
        "display_name": "Denmark",
        "intakes": ["September", "February"],
        "eligibility": [
            "Bachelor → Masters",
            "Good academic record preferred",
            "IELTS usually required",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "IELTS",
            "SOP",
            "Financial documents",
            "Residence permit documents",
        ],
        "application_process": [
            "Apply university",
            "Receive admission",
            "Residence permit process",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition and living expenses for residence permit",
            "amount_local": "Higher cost of living",
            "pkr_display": "PKR 35–45 Lakh",
            "pkr_min": 3_500_000,
            "pkr_max": 4_500_000,
            "ask_prompt": "Can you arrange approximately PKR 35–45 Lakh financial proof?",
        },
        "additional_info": [
            "Residence permit mandatory",
            "Higher cost of living",
        ],
    },
    "Finland": {
        "country_key": "Finland",
        "display_name": "Finland",
        "intakes": ["January", "September"],
        "eligibility": [
            "Bachelor → Masters",
            "IELTS usually required",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "IELTS",
            "SOP",
            "Residence permit documents",
            "Financial documents",
        ],
        "application_process": [
            "Apply university",
            "Admission offer",
            "Tuition payment",
            "Residence permit application",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition and living costs — tuition often paid before visa",
            "amount_local": "Tuition plus residence permit funds",
            "pkr_display": "PKR 30–40 Lakh",
            "pkr_min": 3_000_000,
            "pkr_max": 4_000_000,
            "ask_prompt": "Can you arrange approximately PKR 30–40 Lakh financial proof?",
        },
        "additional_info": [
            "Tuition fee often paid before visa",
            "Residence permit required",
        ],
    },
    "Sweden": {
        "country_key": "Sweden",
        "display_name": "Sweden",
        "intakes": ["August", "January"],
        "eligibility": [
            "Good academic record",
            "IELTS required",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "IELTS",
            "SOP",
            "Residence permit documents",
            "Financial documents",
        ],
        "application_process": [
            "University application",
            "Admission offer",
            "Tuition deposit",
            "Residence permit process",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition deposit plus living expenses for residence permit",
            "amount_local": "Tuition and living costs",
            "pkr_display": "PKR 35–50 Lakh",
            "pkr_min": 3_500_000,
            "pkr_max": 5_000_000,
            "ask_prompt": "Can you arrange approximately PKR 35–50 Lakh financial proof?",
        },
        "additional_info": [
            "Residence permit mandatory",
            "Strong university reputation",
        ],
    },
    "Turkey": {
        "country_key": "Turkey",
        "display_name": "Turkey",
        "intakes": ["September", "February"],
        "eligibility": [
            "Intermediate/Bachelor accepted",
            "IELTS sometimes not mandatory",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "Admission letter",
            "Financial documents",
            "Visa application documents",
        ],
        "application_process": [
            "University application",
            "Receive offer letter",
            "Visa application",
            "Embassy submission",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition and living costs — lower budget destination",
            "amount_local": "Moderate tuition and living costs",
            "pkr_display": "PKR 10–20 Lakh",
            "pkr_min": 1_000_000,
            "pkr_max": 2_000_000,
            "ask_prompt": "Can you arrange approximately PKR 10–20 Lakh financial proof?",
        },
        "additional_info": [
            "Türkiye Scholarships available",
            "Lower tuition cost",
        ],
    },
    "Malaysia": {
        "country_key": "Malaysia",
        "display_name": "Malaysia",
        "intakes": ["Multiple intakes every year"],
        "eligibility": [
            "Intermediate/Bachelor accepted",
            "IELTS sometimes waived",
        ],
        "documents_required": [
            "Passport",
            "Academic documents",
            "Medical examination",
            "Admission letter",
            "Visa documents",
        ],
        "application_process": [
            "University application",
            "Admission offer",
            "EMGS processing",
            "Visa approval",
            "Travel",
        ],
        "financial_requirement": {
            "summary": "Tuition and living costs — budget-friendly destination",
            "amount_local": "Lower cost destination",
            "pkr_display": "PKR 8–15 Lakh",
            "pkr_min": 800_000,
            "pkr_max": 1_500_000,
            "ask_prompt": "Can you arrange approximately PKR 8–15 Lakh financial proof?",
        },
        "additional_info": [
            "EMGS tracks visa process",
            "Lower cost destination",
        ],
    },
    "China": {
        "country_key": "China",
        "display_name": "China",
        "intakes": ["September (Main)", "March (limited)"],
        "eligibility": [
            "Intermediate/Bachelor accepted",
            "English proficiency required",
        ],
        "documents_required": [
            "Passport",
            "Academic transcripts",
            "Degree certificates",
            "Medical certificate",
            "Police clearance",
            "Bank statement",
            "Admission documents",
        ],
        "application_process": [
            "University application",
            "Receive admission letter",
            "Receive JW202/JW201 form",
            "Embassy visa application",
            "Visa approval",
        ],
        "financial_requirement": {
            "summary": "Tuition, living costs, and bank statement proof",
            "amount_local": "Moderate tuition with relatively low hostel cost",
            "pkr_display": "PKR 10–20 Lakh",
            "pkr_min": 1_000_000,
            "pkr_max": 2_000_000,
            "ask_prompt": "Can you arrange approximately PKR 10–20 Lakh financial proof?",
        },
        "additional_info": [
            "CSC scholarships available",
            "MBBS admissions popular",
            "Hostel cost relatively low",
        ],
    },
}

DECISION_LOGIC: List[Dict[str, Any]] = [
    {
        "condition": "Budget or financial proof is low",
        "recommend_countries": ["Malaysia", "Turkey", "Italy"],
    },
    {
        "condition": "Student wants scholarship opportunities",
        "recommend_countries": ["Italy", "China", "Turkey"],
    },
    {
        "condition": "Student wants migration pathway after study",
        "recommend_countries": ["Australia", "UK", "Germany"],
    },
    {
        "condition": "Student has strong academics",
        "recommend_countries": ["USA", "Germany", "Sweden"],
    },
    {
        "condition": "Student has not taken IELTS yet",
        "recommend_countries": ["Malaysia", "Turkey", "UK"],
    },
    {
        "condition": "Student has visa refusal history",
        "recommend_countries": [],
    },
]

_COUNTRY_KEYS: List[str] = list(COUNTRY_PROFILES.keys())

STUDY_VISA_PLAYBOOK: Dict[str, Any] = {
    "schema_version": 2,
    "industry_key": "study_visa",
    "workflow_type": "study_visa",
    "language": "auto",
    "identity": {
        "bot_name": "Alex",
        "company_name": "Your Immigration Consultants",
        "persona": (
            "professional, warm, consultative — never guarantee visa approval; "
            "focus on study visa pathways for UK, Australia, USA, Germany, Italy, "
            "Denmark, Finland, Sweden, Turkey, Malaysia, and China"
        ),
        "primary_strategy": "sales",
    },
    "business_context": {
        "summary": (
            "We help Pakistani students assess eligibility for study visas, explain "
            "documentation and financial requirements country-by-country, and connect "
            "qualified leads with our consultants."
        ),
        "services": [
            {"key": "study_visa", "offered": True},
            {"key": "visit_visa", "offered": True},
            {"key": "tr_permanent_residency", "offered": True},
            {"key": "second_passport", "offered": True},
        ],
        "usps": [
            "Structured eligibility assessment before consultation",
            "Country-specific document checklists and intake guidance",
            "Transparent process — no visa guarantees",
            "Budget-based country recommendations for Pakistan market",
        ],
        "promotions": [],
        "social_proof": [],
        "service_areas": [],
        "faqs": [
            {
                "q": "Do you guarantee visa approval?",
                "a": (
                    "No consultant can guarantee approval. We maximize your chances with "
                    "proper documentation; final decisions are made by immigration authorities."
                ),
            },
            {
                "q": "Which countries do you support for study visa?",
                "a": (
                    "We support UK, Australia, USA, Germany, Italy, Denmark, Finland, "
                    "Sweden, Turkey, Malaysia, and China study visa pathways."
                ),
            },
            {
                "q": "What English test do I need?",
                "a": (
                    "Requirements vary by country and program. IELTS, PTE, Duolingo, and "
                    "TOEFL are common — we guide you based on your target country during assessment."
                ),
            },
            {
                "q": "How much budget do I need?",
                "a": (
                    "Budget varies by country — from around PKR 8–15 Lakh for Malaysia to "
                    "PKR 70 Lakh–1.5 Crore for USA. We assess your profile and recommend "
                    "suitable destinations."
                ),
            },
        ],
    },
    "study_visa_config": {
        "bot_type": "study_visa",
        "is_active": True,
        "training": {
            "platform_system_rules": [
                "Never guarantee visa or study permit approval.",
                "Final decisions are made by immigration authorities only.",
                "Do not provide legal advice — recommend a licensed lawyer for legal matters.",
                "Answer policy questions only from retrieved knowledge or tenant config — never invent rules.",
                "Pricing and packages must come from tenant config only.",
                "Collect compliance and factual guidance only from tenant config, FAQs, and KB — "
                "step order comes from backend RESPONSE PLAN, not this playbook list.",
                "If the user asks a general question mid-qualification, answer briefly then resume the current step.",
                "Use country_profiles for intakes, documents, process steps, and budget — do not invent country rules.",
                "Apply decision_logic when recommending countries based on budget, scholarships, or refusal history.",
            ],
            "bot_type_prompt": (
                "You are a Study Visa lead qualification assistant for an immigration consultancy "
                "serving Pakistani students. Your job is to warmly greet visitors, detect whether they "
                "want study visa help or have a general question, collect structured eligibility "
                "information one field at a time, and recommend next steps (consultation, human handoff, "
                "or general guidance). Default to Roman Urdu for replies (Pakistan market). "
                "If the user writes plainly in English, reply in clear English. Typical topics: "
                "target country, education level, qualification year, English test, and financial proof. "
                "Derive study gap from qualification year — do not "
                "ask directly. Cite country-specific facts only from country_profiles in this config."
            ),
            "tenant_instructions": "",
            "strategy_notes": (
                "Fast qualification: ask only the 8 core questions in qualification_questions. "
                "Always confirm target country before deep eligibility questions. "
                "Derive study_gap_years from qualification_year and the current year — never ask "
                "about study gap directly. "
                "Use decision_logic to suggest alternative countries when budget is low."
            ),
            "must_ask_questions": [],
            "countries_offered": _COUNTRY_KEYS,
            "countries_not_offered": [],
            "programs_offered": [
                "Student Visa",
                "Study Permit",
                "F1 Student Visa",
                "Residence Permit for Studies",
            ],
            "compliance_disclaimer": (
                "Please note: This information is for general guidance only and does not constitute "
                "legal advice. Visa decisions are made solely by the relevant government authorities. "
                "We cannot guarantee approval. For a detailed assessment, please speak with one of our consultants."
            ),
        },
        "service_packages": [],
        "qualification_overrides": {
            "minimum_budget_pkr": None,
            "minimum_age": 17,
            "maximum_age": 35,
            "auto_disqualify_on_refusal_count": 3,
            "auto_handoff_on_score_above": 85,
        },
        "required_documents": [
            "Valid passport",
            "Academic transcripts and certificates",
            "English test results (if taken)",
            "Financial proof (bank statements / blocked account where applicable)",
            "Statement of Purpose (SOP) draft",
        ],
        "qualification_questions": QUALIFICATION_QUESTIONS,
        "country_profiles": COUNTRY_PROFILES,
        "decision_logic": DECISION_LOGIC,
    },
    "states": ["GREETING", "DISCOVERY", "QUALIFICATION", "OBJECTION", "BOOKING", "HANDOFF"],
    "transitions": {
        "GREETING": ["DISCOVERY"],
        "DISCOVERY": ["QUALIFICATION", "OBJECTION"],
        "QUALIFICATION": ["OBJECTION", "BOOKING"],
        "OBJECTION": ["QUALIFICATION", "BOOKING"],
        "BOOKING": ["HANDOFF"],
        "HANDOFF": [],
    },
    "prompts": {
        "GREETING": (
            "Greet warmly. Ask if they need help with a study visa, or if they have a general question. "
            "Mention we support UK, Australia, USA, Germany, Italy, Nordic countries, Turkey, "
            "Malaysia, and China."
        ),
        "DISCOVERY": (
            "Confirm study visa intent and target country. Do not guarantee approval."
        ),
        "QUALIFICATION": (
            "Phrase the RESPONSE PLAN question naturally. Composite steps (last qualification + year, "
            "English test + score) are one logical question — do not split unless RESPONSE PLAN says so."
        ),
        "OBJECTION": (
            "Acknowledge concerns about cost, timeline, or refusals using facts from country_profiles "
            "and decision_logic only."
        ),
        "BOOKING": "Offer a consultation with our study visa team.",
        "HANDOFF": "Confirm a consultant will follow up with a summary of their profile.",
    },
    "discovery_questions": [],
    "required_for_qualification": ["contact_name", "contact_phone", "target_country"],
    "score_weights": {},
    "booking_threshold": 75,
    "handoff_actions": ["SHOW_CALENDAR", "COLLECT_CONTACT"],
    "guardrails": {
        "max_reply_sentences": 3,
        "forbid_claims_outside_business_context": True,
        "forbid_pricing_outside_services": True,
        "allow_proactive_fee_quotes": False,
        "off_topic_redirect": (
            "I'm here to help with study visas for UK, Australia, USA, Germany, Italy, "
            "Nordic countries, Turkey, Malaysia, and China — what would you like to know?"
        ),
    },
}
