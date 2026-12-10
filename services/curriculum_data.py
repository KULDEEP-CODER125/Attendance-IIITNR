"""
Official IIIT Naya Raipur B.Tech Curriculum & Multidisciplinary Minor Streams Data.

Notice on Subject Codes & Verification:
- Individual course codes and per-subject credit splits were NOT present in the
  transcribed curriculum source pages (only semester credit totals for Sem 1=21,
  Sem 2=21, Sem 7=19, Sem 8=12 were provided).
- Per requirements, official codes are NOT invented; `subject_code` is left `None`
  (`TBD` in UI) and `needs_admin_verification=True` is marked where Admin review
  is recommended (missing course codes, credit distribution, minor stream mapping,
  Sem 6/7 branch-specific electives, or minor spelling differences such as
  "Experimental" vs "Experiential").
"""

CURRICULUM_VERSION = "IIITNR-BTech-v1"

OFFICIAL_BRANCHES = [
    {"code": "CSE", "name": "Computer Science and Engineering"},
    {"code": "DSAI", "name": "Data Science and Artificial Intelligence"},
    {"code": "ECE", "name": "Electronics and Communication Engineering"},
]

SEMESTER_CREDIT_TOTALS = {
    "1": 21,
    "2": 21,
    "7": 19,
    "8": 12,
}

# 6 Multidisciplinary Minor Streams (Part 5) — 5 progressive courses (Minor I..V across Sem 3..7)
MINOR_STREAMS = {
    "Digital Forensics": [
        ("3", "Introduction to Digital Forensics"),
        ("4", "Computer and File System Forensics"),
        ("5", "Network and Cloud Forensics"),
        ("6", "Mobile and IoT Device Forensics"),
        ("7", "Malware Analysis and Forensic Reporting"),
    ],
    "Business Informatics": [
        ("3", "Fundamentals of Business Informatics"),
        ("4", "Enterprise Resource Planning (ERP) Systems"),
        ("5", "Business Data Analytics"),
        ("6", "Business Process Management"),
        ("7", "Digital Transformation and Strategic IT Management"),
    ],
    "Digital Humanities": [
        ("3", "Introduction to Digital Humanities"),
        ("4", "Digital Text and Corpus Linguistics"),
        ("5", "Digital Archives, Mapping, and Storytelling"),
        ("6", "Data, Culture, and Algorithmic Interpretation"),
        ("7", "Research Methods and Project in Digital Humanities"),
    ],
    "Electrical Vehicle Technology": [
        ("3", "Fundamentals of Electric Vehicles"),
        ("4", "Electric Drive Systems and Motor Control"),
        ("5", "Battery Management Systems (BMS) and Charging Infrastructure"),
        ("6", "Power Electronics for EVs"),
        ("7", "EV System Integration and Autonomous Features"),
    ],
    "Quantum Technologies": [
        ("3", "Introduction to Quantum Computing"),
        ("4", "Quantum Materials and Devices"),
        ("5", "Fundamentals of Photonics"),
        ("6", "Quantum Information Theory"),
        ("7", "Quantum Communication and Networks"),
    ],
    "Innovation, Entrepreneurial and Venture Development (IEV)": [
        ("3", "Creativity, Innovation, and Entrepreneurship Fundamentals"),
        ("4", "Business Model Development and Validation"),
        ("5", "Technology Prototyping and Product Development"),
        ("6", "Startup Finance, Legal, and Regulatory Frameworks"),
        ("7", "Venture Launch and Growth Strategies"),
    ],
}

# Common Semester 1 (CSE, DSAI, ECE) — 9 compulsory courses (Total semester credits: 21)
COMMON_SEM_1 = [
    ("Linear Algebra and Matrix Analysis", "Theory", "Compulsory", True, True),
    ("Calculus", "Theory", "Compulsory", True, True),
    ("Problem Solving with C Programming", "Theory", "Compulsory", True, True),
    ("Digital Electronics using Verilog", "Theory", "Compulsory", True, True),
    ("International Language Competency", "Theory", "Compulsory", True, True),
    ("IT Workshop / Full Stack Prototyping with AI Support", "Practical", "Compulsory", True, True),
    ("Entrepreneurship and Design Thinking", "Theory", "Compulsory", True, True),
    ("Internet of Things", "Theory", "Compulsory", True, True),
    ("Environmental Studies", "Theory", "Compulsory", True, True),
]

# Common Semester 2 (CSE, DSAI, ECE) — 9 compulsory courses (Total semester credits: 21)
COMMON_SEM_2 = [
    ("Quantum Mechanics", "Theory", "Compulsory", True, True),
    ("Probability and Statistics", "Theory", "Compulsory", True, True),
    ("Data Structures", "Theory", "Compulsory", True, True),
    ("Signals and Systems", "Theory", "Compulsory", True, True),
    ("Introduction to AI/ML", "Theory", "Compulsory", True, True),
    ("Communication and Discourse Strategies", "Theory", "Compulsory", True, True),
    ("Human Values and Professional Ethics", "Theory", "Compulsory", True, True),
    ("3D Printing and Prototype Design", "Practical", "Compulsory", True, True),
    ("Constitution of India", "Theory", "Compulsory", True, True),
]

# Branch-specific Semesters 3–5 compulsory lists (Parts 4C–4K)
BRANCH_SEM_COURSES = {
    "DSAI": {
        "3": [
            ("Discrete Mathematics", "Theory", "Compulsory", True, True),
            ("Design and Analysis of Algorithms", "Theory", "Compulsory", True, True),
            ("Database Management Systems", "Theory", "Compulsory", True, True),
            ("Operating Systems", "Theory", "Compulsory", True, True),
            ("Object Oriented Programming", "Theory", "Compulsory", True, True),
            ("Optimization Methods", "Theory", "Compulsory", True, True),
            ("Communication Systems", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - I", "Theory", "Minor", True, True),
            ("Course on Indian Knowledge Systems", "Theory", "Compulsory", True, True),
        ],
        "4": [
            ("Graph Theory", "Theory", "Compulsory", True, True),
            ("AI Foundations", "Theory", "Compulsory", True, True),
            ("Applied Machine Learning", "Theory", "Compulsory", True, True),
            ("Pattern Recognition", "Theory", "Compulsory", True, True),
            ("Statistical Data Analysis", "Theory", "Compulsory", True, True),
            ("Data Visualization", "Theory", "Compulsory", True, True),
            ("Data Mining", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - II", "Theory", "Minor", True, True),
            ("Experimental Learning through Mini Project", "Practical", "Project", True, True),
            ("Community Services", "Practical", "Compulsory", True, True),
            ("NSS / ISR Activities", "Practical", "Compulsory", True, True),
        ],
        "5": [
            ("Computer Vision", "Theory", "Compulsory", True, True),
            ("Natural Language Processing", "Theory", "Compulsory", True, True),
            ("Deep Learning", "Theory", "Compulsory", True, True),
            ("Robotics", "Theory", "Compulsory", True, True),
            ("Reinforcement Learning", "Theory", "Compulsory", True, True),
            ("Project - I (Research Methodology)", "Practical", "Project", True, True),
            ("Multidisciplinary Minor - III", "Theory", "Minor", True, True),
            ("Introduction to Finance", "Theory", "Compulsory", True, True),
        ],
    },
    "CSE": {
        "3": [
            ("Discrete Mathematics", "Theory", "Compulsory", True, True),
            ("Design and Analysis of Algorithms", "Theory", "Compulsory", True, True),
            ("Database Management Systems", "Theory", "Compulsory", True, True),
            ("Operating Systems", "Theory", "Compulsory", True, True),
            ("Object Oriented Programming", "Theory", "Compulsory", True, True),
            ("Optimization Methods", "Theory", "Compulsory", True, True),
            ("Communication Systems", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - I", "Theory", "Minor", True, True),
            ("Course on Indian Knowledge Systems", "Theory", "Compulsory", True, True),
        ],
        "4": [
            ("Graph Theory", "Theory", "Compulsory", True, True),
            ("Computer Networks", "Theory", "Compulsory", True, True),
            ("Computer Graphics and Visualization", "Theory", "Compulsory", True, True),
            ("Embedded Systems Design", "Theory", "Compulsory", True, True),
            ("Applied Machine Learning", "Theory", "Compulsory", True, True),
            ("Finite Automata and Formal Languages", "Theory", "Compulsory", True, True),
            ("Computer Organization and Architecture", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - II", "Theory", "Minor", True, True),
            ("Experiential Learning through Mini Project", "Practical", "Project", True, True),
            ("Community Services", "Practical", "Compulsory", True, True),
            ("NSS / ISR Activities", "Practical", "Compulsory", True, True),
        ],
        "5": [
            ("Cloud Computing", "Theory", "Compulsory", True, True),
            ("Cryptography", "Theory", "Compulsory", True, True),
            ("Deep Learning", "Theory", "Compulsory", True, True),
            ("Robotics", "Theory", "Compulsory", True, True),
            ("Contemporary Practices in Software Engineering", "Theory", "Compulsory", True, True),
            ("Project - I (Research Methodology)", "Practical", "Project", True, True),
            ("Multidisciplinary Minor - III", "Theory", "Minor", True, True),
            ("Introduction to Finance", "Theory", "Compulsory", True, True),
        ],
    },
    "ECE": {
        "3": [
            ("Optimization Techniques", "Theory", "Compulsory", True, True),
            ("Embedded Systems Design", "Theory", "Compulsory", True, True),
            ("Communication Systems", "Theory", "Compulsory", True, True),
            ("Design and Analysis of Algorithms", "Theory", "Compulsory", True, True),
            ("Object Oriented Programming", "Theory", "Compulsory", True, True),
            ("Electronic Circuit-I", "Theory", "Compulsory", True, True),
            ("Electromagnetic Field Theory", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - I", "Theory", "Minor", True, True),
            ("Course on Indian Knowledge Systems", "Theory", "Compulsory", True, True),
        ],
        "4": [
            ("Machine Learning Algorithms", "Theory", "Compulsory", True, True),
            ("Digital Signal Processing", "Theory", "Compulsory", True, True),
            ("Digital Communication", "Theory", "Compulsory", True, True),
            ("Applied Communication Engineering", "Theory", "Compulsory", True, True),
            ("Electronic Circuit-II", "Theory", "Compulsory", True, True),
            ("Network Analysis-2", "Theory", "Compulsory", True, True),
            ("FPGA-based System Design", "Theory", "Compulsory", True, True),
            ("Multidisciplinary Minor - II", "Theory", "Minor", True, True),
            ("Experiential Learning through Mini Project", "Practical", "Project", True, True),
            ("Community Services", "Practical", "Compulsory", True, True),
            ("NSS / ISR Activities", "Practical", "Compulsory", True, True),
        ],
        "5": [
            ("Microelectronics", "Theory", "Compulsory", True, True),
            ("Digital Communication-II", "Theory", "Compulsory", True, True),
            ("Control Systems", "Theory", "Compulsory", True, True),
            ("VLSI Design and IC Technology", "Theory", "Compulsory", True, True),
            ("Introduction to Robotics and UAV", "Theory", "Compulsory", True, True),
            ("Project - I (Research Methodology)", "Practical", "Project", True, True),
            ("Multidisciplinary Minor - III", "Theory", "Minor", True, True),
            ("Introduction to Finance", "Theory", "Compulsory", True, True),
        ],
    },
}

# Semester 6 (Parts 4L) — Configurable electives stored as Optional/Elective (is_compulsory=False)
# plus Co-Curricular and Multidisciplinary Minor - IV slot.
COMMON_SEM_6 = [
    ("Program Elective - I", "Elective", "Elective", False, True),
    ("Program Elective - II", "Elective", "Elective", False, True),
    ("Program Elective - III", "Elective", "Elective", False, True),
    ("Open Elective - I", "Elective", "Open Elective", False, True),
    ("Open Elective - II", "Elective", "Open Elective", False, True),
    ("Open Elective - III", "Elective", "Open Elective", False, True),
    ("Multidisciplinary Minor - IV", "Theory", "Minor", True, True),
    ("Indian Foreign Language", "Elective", "Optional", False, True),
    ("Regional Language", "Elective", "Optional", False, True),
    ("Co-Curricular and Extracurricular Activities", "Practical", "Compulsory", True, True),
]

# Semester 7 (Parts 4M) — Total credits: 19
COMMON_SEM_7 = [
    ("Minor Project", "Practical", "Project", True, True),
    ("Program Elective - III", "Elective", "Elective", False, True),
    ("Program Elective - IV", "Elective", "Elective", False, True),
    ("Open Elective - I", "Elective", "Open Elective", False, True),
    ("Multidisciplinary Minor - V", "Theory", "Minor", True, True),
    ("History of Indian Civilizations", "Elective", "Optional", False, True),
    ("Kautilya's Arthashastra", "Elective", "Optional", False, True),
    ("Vedic Mathematics", "Elective", "Optional", False, True),
    ("Vedic Corpus Wisdom from the Ages", "Elective", "Optional", False, True),
    ("Panini's Grammar", "Elective", "Optional", False, True),
    ("Internship (Summer Semester)", "Practical", "Project", True, True),
]

# Semester 8 (Parts 4N) — Total credits: 12
COMMON_SEM_8 = [
    ("Major Project", "Practical", "Project", True, False),
    ("MOOC / NPTEL Elective Option", "Elective", "Optional", False, True),
]


def iter_curriculum_entries():
    """
    Yields standardized dicts for every official curriculum subject and every
    multidisciplinary minor stream course for seeding into `subjects`.
    """
    sem_to_year = {
        "1": "1st Year", "2": "1st Year",
        "3": "2nd Year", "4": "2nd Year",
        "5": "3rd Year", "6": "3rd Year",
        "7": "4th Year", "8": "4th Year",
    }

    for b in OFFICIAL_BRANCHES:
        branch = b["code"]
        for sem, rows in [("1", COMMON_SEM_1), ("2", COMMON_SEM_2),
                          ("6", COMMON_SEM_6), ("7", COMMON_SEM_7), ("8", COMMON_SEM_8)]:
            for name, stype, cat, is_comp, needs_verif in rows:
                yield {
                    "branch": branch,
                    "academic_year": sem_to_year[sem],
                    "semester": sem,
                    "subject_name": name,
                    "subject_code": None,
                    "subject_type": stype,
                    "subject_category": cat,
                    "is_compulsory": is_comp,
                    "minor_stream": None,
                    "credits": None,
                    "curriculum_version": CURRICULUM_VERSION,
                    "needs_admin_verification": needs_verif,
                }

        for sem, rows in BRANCH_SEM_COURSES[branch].items():
            for name, stype, cat, is_comp, needs_verif in rows:
                yield {
                    "branch": branch,
                    "academic_year": sem_to_year[sem],
                    "semester": sem,
                    "subject_name": name,
                    "subject_code": None,
                    "subject_type": stype,
                    "subject_category": cat,
                    "is_compulsory": is_comp,
                    "minor_stream": None,
                    "credits": None,
                    "curriculum_version": CURRICULUM_VERSION,
                    "needs_admin_verification": needs_verif,
                }

        # Minor stream courses: separate catalogue (`subject_category='Minor'`, `is_compulsory=False`)
        for stream_name, courses in MINOR_STREAMS.items():
            for sem, course_name in courses:
                yield {
                    "branch": branch,
                    "academic_year": sem_to_year[sem],
                    "semester": sem,
                    "subject_name": course_name,
                    "subject_code": None,
                    "subject_type": "Theory",
                    "subject_category": "Minor",
                    "is_compulsory": False,
                    "minor_stream": stream_name,
                    "credits": None,
                    "curriculum_version": CURRICULUM_VERSION,
                    "needs_admin_verification": True,
                }
