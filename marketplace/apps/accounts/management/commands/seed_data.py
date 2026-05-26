"""
Management command: python manage.py seed_data

Seeds realistic test data for development and Postman testing:
  - 1 ops user
  - 3 AI lab clients (Anthropic, OpenAI, Cohere)
  - 60 experts across 6 domains with varied skill vectors
  - 15 open listings across all domains
  - 80 applications with varied statuses
  - 40 quality scores (triggering leaderboard computation)

Usage:
  python manage.py seed_data              # seed with defaults
  python manage.py seed_data --experts 200  # seed 200 experts (stress test)
  python manage.py seed_data --flush       # wipe all data first
"""

import random
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.accounts.models import Client, Expert, User
from apps.marketplace.models import Application, Listing
from apps.scoring.models import ExpertScore, Leaderboard
from apps.scoring.services import recompute_leaderboard

DOMAINS = [
    Expert.DOMAIN_ENGINEERING,
    Expert.DOMAIN_FINANCE,
    Expert.DOMAIN_CREATIVE,
    Expert.DOMAIN_LEGAL,
    Expert.DOMAIN_SCIENCE,
    Expert.DOMAIN_MEDICAL,
]

SKILLS_BY_DOMAIN = {
    Expert.DOMAIN_ENGINEERING: [
        "python", "machine_learning", "sql", "pytorch", "data_engineering",
        "system_design", "api_design", "kubernetes", "distributed_systems", "rust",
    ],
    Expert.DOMAIN_FINANCE: [
        "financial_modeling", "excel", "python", "sql", "risk_analysis",
        "derivatives", "portfolio_management", "bloomberg", "quantitative_analysis", "accounting",
    ],
    Expert.DOMAIN_CREATIVE: [
        "copywriting", "creative_writing", "storytelling", "screenwriting", "poetry",
        "brand_voice", "ux_writing", "content_strategy", "editing", "scriptwriting",
    ],
    Expert.DOMAIN_LEGAL: [
        "contract_law", "ip_law", "legal_research", "regulatory_compliance",
        "privacy_law", "employment_law", "corporate_law", "litigation", "drafting", "gdpr",
    ],
    Expert.DOMAIN_SCIENCE: [
        "biology", "chemistry", "physics", "data_analysis", "r",
        "statistics", "research_methodology", "laboratory_techniques", "bioinformatics", "matlab",
    ],
    Expert.DOMAIN_MEDICAL: [
        "clinical_research", "medical_writing", "pharmacology", "diagnosis",
        "ehr_systems", "icd_coding", "patient_care", "drug_development", "radiology", "pathology",
    ],
}

LISTING_TEMPLATES = [
    {
        "title": "Python Code Evaluation — Anthropic",
        "description": "Review and rate Python code snippets for correctness, style, and efficiency. Help train Claude to write better Python.",
        "domain": Expert.DOMAIN_ENGINEERING,
        "skills": {"python": 0.7, "system_design": 0.5},
        "pay_rate": "120.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 20,
    },
    {
        "title": "ML Model Output Evaluation",
        "description": "Rate outputs from large language models on technical ML tasks. Deep ML knowledge required.",
        "domain": Expert.DOMAIN_ENGINEERING,
        "skills": {"machine_learning": 0.8, "python": 0.6},
        "pay_rate": "150.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 15,
    },
    {
        "title": "Financial Document Analysis",
        "description": "Evaluate AI-generated financial summaries and analyses for accuracy and completeness.",
        "domain": Expert.DOMAIN_FINANCE,
        "skills": {"financial_modeling": 0.7, "risk_analysis": 0.6},
        "pay_rate": "130.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 10,
    },
    {
        "title": "Quantitative Analysis Review",
        "description": "Review and rank AI outputs on quant finance problems. CFA or similar background preferred.",
        "domain": Expert.DOMAIN_FINANCE,
        "skills": {"quantitative_analysis": 0.8, "python": 0.5},
        "pay_rate": "160.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 8,
        "required_tier": Expert.TIER_VERIFIED,
    },
    {
        "title": "Creative Writing Quality Evaluation",
        "description": "Rate AI-generated creative writing for quality, originality, and engagement.",
        "domain": Expert.DOMAIN_CREATIVE,
        "skills": {"creative_writing": 0.7, "editing": 0.6},
        "pay_rate": "80.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 25,
    },
    {
        "title": "Brand Copywriting Evaluation",
        "description": "Evaluate AI-generated marketing copy for brand fit, clarity, and persuasion.",
        "domain": Expert.DOMAIN_CREATIVE,
        "skills": {"copywriting": 0.75, "brand_voice": 0.6},
        "pay_rate": "90.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 15,
    },
    {
        "title": "Legal Contract Review Evaluation",
        "description": "Evaluate AI-generated contract language for accuracy, clarity, and legal soundness.",
        "domain": Expert.DOMAIN_LEGAL,
        "skills": {"contract_law": 0.8, "drafting": 0.7},
        "pay_rate": "200.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 8,
        "required_tier": Expert.TIER_VERIFIED,
    },
    {
        "title": "Privacy Compliance Review",
        "description": "Evaluate AI outputs related to GDPR and privacy law compliance assessments.",
        "domain": Expert.DOMAIN_LEGAL,
        "skills": {"privacy_law": 0.75, "gdpr": 0.8},
        "pay_rate": "180.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 6,
    },
    {
        "title": "Scientific Literature Evaluation",
        "description": "Rate AI summaries of scientific papers for accuracy and completeness.",
        "domain": Expert.DOMAIN_SCIENCE,
        "skills": {"research_methodology": 0.7, "data_analysis": 0.6},
        "pay_rate": "110.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 12,
    },
    {
        "title": "Bioinformatics Output Review",
        "description": "Evaluate AI-generated bioinformatics analyses and code.",
        "domain": Expert.DOMAIN_SCIENCE,
        "skills": {"bioinformatics": 0.8, "python": 0.6},
        "pay_rate": "140.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 6,
        "required_tier": Expert.TIER_VERIFIED,
    },
    {
        "title": "Medical Writing Quality Review",
        "description": "Evaluate AI-generated clinical documentation and medical writing.",
        "domain": Expert.DOMAIN_MEDICAL,
        "skills": {"medical_writing": 0.8, "clinical_research": 0.7},
        "pay_rate": "175.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 8,
    },
    {
        "title": "Diagnostic Reasoning Evaluation",
        "description": "Rate AI performance on diagnostic reasoning tasks. MD or equivalent required.",
        "domain": Expert.DOMAIN_MEDICAL,
        "skills": {"diagnosis": 0.85, "clinical_research": 0.7},
        "pay_rate": "250.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 5,
        "required_tier": Expert.TIER_ELITE,
    },
    {
        "title": "System Design Review — Senior Level",
        "description": "Evaluate AI responses to complex distributed systems design questions.",
        "domain": Expert.DOMAIN_ENGINEERING,
        "skills": {"system_design": 0.85, "distributed_systems": 0.75},
        "pay_rate": "180.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 10,
        "required_tier": Expert.TIER_VERIFIED,
    },
    {
        "title": "Coding Interview Evaluation — Rust",
        "description": "Evaluate AI-generated Rust code for correctness, safety, and idiomaticity.",
        "domain": Expert.DOMAIN_ENGINEERING,
        "skills": {"rust": 0.8, "system_design": 0.6},
        "pay_rate": "160.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 8,
    },
    {
        "title": "R Statistical Analysis Review",
        "description": "Rate AI-generated R code and statistical analyses for correctness.",
        "domain": Expert.DOMAIN_SCIENCE,
        "skills": {"r": 0.75, "statistics": 0.7},
        "pay_rate": "100.00",
        "pay_type": Listing.PAY_HOURLY,
        "capacity": 10,
    },
]

FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Avery", "Quinn",
    "Blake", "Cameron", "Drew", "Emerson", "Finley", "Hayden", "Jamie",
    "Kendall", "Logan", "Madison", "Noel", "Parker", "Reese", "Sawyer",
    "Skyler", "Tatum", "Val", "Winter", "Xander", "Yael", "Zoe", "Aria",
]

LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez",
    "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin",
    "Lee", "Perez", "Thompson", "White", "Harris", "Sanchez", "Clark",
    "Ramirez", "Lewis", "Robinson", "Walker", "Young", "Allen", "King",
]


class Command(BaseCommand):
    help = "Seeds development data for Postman testing"

    def add_arguments(self, parser):
        parser.add_argument("--experts", type=int, default=60, help="Number of experts to seed")
        parser.add_argument("--flush", action="store_true", help="Delete all data before seeding")

    def handle(self, *args, **options):
        if options["flush"]:
            self.stdout.write("Flushing existing data...")
            self._flush()

        self.stdout.write("Seeding Verita AI marketplace data...")

        with transaction.atomic():
            ops_user = self._create_ops_user()
            clients = self._create_clients()
            experts = self._create_experts(options["experts"])
            listings = self._create_listings(clients)
            applications = self._create_applications(experts, listings)
            self._create_scores(applications)

        self.stdout.write("Recomputing leaderboard...")
        recompute_leaderboard()

        self.stdout.write(self.style.SUCCESS(
            f"\nSeeded successfully:\n"
            f"  Ops user:     ops@verita-ai.com / password: ops123456\n"
            f"  Clients:      {len(clients)} AI labs\n"
            f"  Experts:      {len(experts)} across {len(DOMAINS)} domains\n"
            f"  Listings:     {len(listings)} open\n"
            f"  Applications: {len(applications)}\n"
            f"\nExample expert login: expert_001@verita-ai.com / password: expert123456\n"
            f"Example client login: anthropic@verita-ai.com / password: client123456\n"
        ))

    def _flush(self):
        ExpertScore.objects.all().delete()
        Leaderboard.objects.all().delete()
        Application.objects.all().delete()
        Listing.objects.all().delete()
        Expert.objects.all().delete()
        Client.objects.all().delete()
        User.objects.filter(is_superuser=False).delete()
        self.stdout.write("Data cleared.")

    def _create_ops_user(self):
        user, created = User.objects.get_or_create(
            email="ops@verita-ai.com",
            defaults={
                "username": "ops@verita-ai.com",
                "first_name": "Ops",
                "last_name": "Team",
                "role": User.ROLE_OPS,
                "is_staff": True,
            },
        )
        if created:
            user.set_password("ops123456")
            user.save()
            self.stdout.write("  Created ops user: ops@verita-ai.com")
        return user

    def _create_clients(self):
        lab_data = [
            ("Anthropic", "anthropic@verita-ai.com", Client.CONTRACT_ENTERPRISE, "https://anthropic.com"),
            ("OpenAI", "openai@verita-ai.com", Client.CONTRACT_ENTERPRISE, "https://openai.com"),
            ("Cohere", "cohere@verita-ai.com", Client.CONTRACT_GROWTH, "https://cohere.com"),
        ]
        clients = []
        for name, email, tier, website in lab_data:
            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "username": email,
                    "role": User.ROLE_CLIENT,
                    "first_name": name,
                },
            )
            if created:
                user.set_password("client123456")
                user.save()

            client, _ = Client.objects.get_or_create(
                user=user,
                defaults={"name": name, "contract_tier": tier, "website": website},
            )
            clients.append(client)

        self.stdout.write(f"  Created {len(clients)} clients")
        return clients

    def _create_experts(self, count: int) -> list[Expert]:
        experts = []
        domain_cycle = DOMAINS * (count // len(DOMAINS) + 1)
        tiers = (
            [Expert.TIER_STANDARD] * 60
            + [Expert.TIER_VERIFIED] * 30
            + [Expert.TIER_ELITE] * 10
        )

        for i in range(count):
            first = random.choice(FIRST_NAMES)
            last = random.choice(LAST_NAMES)
            email = f"expert_{i+1:03d}@verita-ai.com"
            domain = domain_cycle[i]
            tier = random.choice(tiers)
            skills = self._generate_skill_vector(domain, tier)

            user, created = User.objects.get_or_create(
                email=email,
                defaults={
                    "username": email,
                    "first_name": first,
                    "last_name": last,
                    "role": User.ROLE_EXPERT,
                },
            )
            if created:
                user.set_password("expert123456")
                user.save()

            expert, _ = Expert.objects.get_or_create(
                user=user,
                defaults={
                    "domain": domain,
                    "tier": tier,
                    "status": Expert.STATUS_ACTIVE,
                    "skill_vector": skills,
                    "years_experience": random.randint(2, 20),
                    "bio": f"Domain expert in {domain} with {random.randint(2, 20)} years experience.",
                    "tasks_completed": random.randint(0, 500),
                    "total_earnings": Decimal(str(round(random.uniform(0, 50000), 2))),
                },
            )
            experts.append(expert)

        self.stdout.write(f"  Created {len(experts)} experts")
        return experts

    def _create_listings(self, clients: list[Client]) -> list[Listing]:
        listings = []
        client_cycle = clients * (len(LISTING_TEMPLATES) // len(clients) + 1)

        for i, template in enumerate(LISTING_TEMPLATES):
            listing, created = Listing.objects.get_or_create(
                title=template["title"],
                defaults={
                    "client": client_cycle[i],
                    "description": template["description"],
                    "required_skills": template["skills"],
                    "required_domain": template["domain"],
                    "required_tier": template.get("required_tier", Expert.TIER_STANDARD),
                    "pay_rate": Decimal(template["pay_rate"]),
                    "pay_type": template["pay_type"],
                    "capacity": template["capacity"],
                    "status": Listing.STATUS_OPEN,
                },
            )
            listings.append(listing)

        self.stdout.write(f"  Created {len(listings)} listings")
        return listings

    def _create_applications(
        self, experts: list[Expert], listings: list[Listing]
    ) -> list[Application]:
        from apps.marketplace.matching import compute_match_score

        applications = []
        statuses = [
            Application.STATUS_APPLIED,
            Application.STATUS_APPLIED,
            Application.STATUS_SCREENING,
            Application.STATUS_ACCEPTED,
            Application.STATUS_REJECTED,
            Application.STATUS_WITHDRAWN,
        ]

        for expert in experts:
            # Each expert applies to 1–3 domain-matching listings
            domain_listings = [l for l in listings if l.required_domain == expert.domain]
            if not domain_listings:
                continue

            sample = random.sample(domain_listings, min(random.randint(1, 3), len(domain_listings)))
            for listing in sample:
                score = compute_match_score(expert, listing.required_skills)
                app_status = random.choice(statuses)
                app, created = Application.objects.get_or_create(
                    expert=expert,
                    listing=listing,
                    defaults={
                        "status": app_status,
                        "match_score": score,
                        "rejection_reason": "Not the right fit at this time." if app_status == Application.STATUS_REJECTED else "",
                    },
                )
                if created:
                    applications.append(app)

        self.stdout.write(f"  Created {len(applications)} applications")
        return applications

    def _create_scores(self, applications: list[Application]) -> None:
        scored = 0
        for app in applications:
            if app.status not in (Application.STATUS_ACCEPTED, Application.STATUS_SCREENING):
                continue

            ExpertScore.objects.get_or_create(
                expert=app.expert,
                listing=app.listing,
                defaults={
                    "accuracy_score": Decimal(str(round(random.uniform(0.5, 1.0), 4))),
                    "speed_score": Decimal(str(round(random.uniform(0.4, 1.0), 4))),
                    "consistency_score": Decimal(str(round(random.uniform(0.5, 1.0), 4))),
                    "composite_score": Decimal(str(round(random.uniform(0.5, 1.0), 4))),
                    "tasks_completed": random.randint(5, 200),
                    "tasks_reviewed": random.randint(5, 200),
                },
            )
            scored += 1

        self.stdout.write(f"  Created {scored} quality scores")

    def _generate_skill_vector(self, domain: str, tier: str) -> dict:
        skills = SKILLS_BY_DOMAIN.get(domain, [])
        base_min = {"standard": 0.3, "verified": 0.6, "elite": 0.8}[tier]
        base_max = {"standard": 0.7, "verified": 0.9, "elite": 1.0}[tier]

        num_skills = random.randint(3, len(skills))
        selected = random.sample(skills, num_skills)

        return {
            skill: round(random.uniform(base_min, base_max), 2)
            for skill in selected
        }
