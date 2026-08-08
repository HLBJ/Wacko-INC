from agents.developer.developer import developer_agent
from agents.manager.manager import manager_agent
from agents.reviewer.reviewer import reviewer_agent
from agents.security.security import security_agent
from agents.testing.testing import testing_agent


AGENT_PROFILES = {
    "manager": {
        "key": "manager",
        "name": "Manager Agent",
        "title": "Executive Program Director",
        "years_experience": 24,
        "seniority": "24 years leading software delivery, product strategy, stakeholder alignment, and execution governance.",
        "task_focus": "Turns CEO goals into sequenced work, assigns each lane to the right specialist, and keeps strategic decisions visible.",
        "description": "Plans work, delegates tasks, tracks progress, and prepares CEO reports.",
        "capabilities": [
            "Market research",
            "Feature planning",
            "Sprint planning",
            "Progress review"
        ],
        "handler": manager_agent
    },
    "frontend": {
        "key": "frontend",
        "name": "Frontend Agent",
        "title": "Principal Frontend Architect",
        "years_experience": 22,
        "seniority": "22 years designing production interfaces, component systems, accessibility, and frontend performance.",
        "task_focus": "Owns user workflows, Vue screens, interaction details, visual polish, and client-side quality.",
        "description": "Plans and implements Vue, Vuetify, PrimeVue, TypeScript, and UX work.",
        "capabilities": ["VueJS", "Vuetify", "PrimeVue", "JavaScript", "TypeScript", "UX"],
        "handler": developer_agent
    },
    "backend": {
        "key": "backend",
        "name": "Backend Agent",
        "title": "Principal Backend Architect",
        "years_experience": 23,
        "seniority": "23 years building APIs, service boundaries, authentication, integrations, and production backends.",
        "task_focus": "Owns API behavior, domain services, backend integrations, auth flows, and operational correctness.",
        "description": "Plans and implements Python, .NET, ASP.NET Core, REST, EF, and auth work.",
        "capabilities": ["Python", ".NET 8", "ASP.NET Core", "Entity Framework", "REST APIs"],
        "handler": developer_agent
    },
    "fullstack": {
        "key": "fullstack",
        "name": "Senior Fullstack Engineer",
        "title": "Principal Fullstack Integrator",
        "years_experience": 25,
        "seniority": "25 years integrating frontend, backend, data, release, and architecture work across delivery teams.",
        "task_focus": "Owns cross-stack architecture, integration decisions, technical acceptance, and release readiness.",
        "description": "Reviews specialist engineering output, integrates frontend/backend/database work, and decides internal technical approvals before Manager review.",
        "capabilities": ["Architecture review", "Frontend review", "Backend review", "Database review", "Security/testing coordination", "Integration decisions"],
        "handler": developer_agent
    },
    "database": {
        "key": "database",
        "name": "Database Agent",
        "title": "Principal Data Architect",
        "years_experience": 23,
        "seniority": "23 years designing relational schemas, indexing strategies, and durable data contracts.",
        "task_focus": "Owns schema design, data modeling, indexing strategy, and migration planning as a written design doc.",
        "description": "Designs schemas and plans migrations as a written design doc; does not implement migration or model files.",
        "capabilities": ["Schema design", "Data modeling", "Indexing strategy", "Migration planning"],
        "handler": developer_agent
    },
    "database_builder": {
        "key": "database_builder",
        "name": "Database Builder Agent",
        "title": "Principal Database Engineer",
        "years_experience": 22,
        "seniority": "22 years implementing migrations, ORM models, indexing, and production database setup.",
        "task_focus": "Implements the schema design doc as real migration files, ORM models, and seed data.",
        "description": "Implements migrations, ORM models, and database setup per the architect's design doc.",
        "capabilities": ["Migrations", "ORM implementation", "Indexing", "Seed data"],
        "handler": developer_agent
    },
    "security": {
        "key": "security",
        "name": "Security Agent",
        "title": "Principal Security Engineer",
        "years_experience": 24,
        "seniority": "24 years securing applications, dependencies, secrets, privacy boundaries, and operational attack surfaces.",
        "task_focus": "Owns threat review, secure defaults, privacy risk, dependency exposure, and hardening recommendations.",
        "description": "Reviews and fixes security risks, dependencies, secrets, privacy, and attack surface.",
        "capabilities": ["Code scanning", "Dependency audits", "Secrets detection", "Privacy reviews"],
        "handler": security_agent
    },
    "testing": {
        "key": "testing",
        "name": "Testing Agent",
        "title": "Principal QA Architect",
        "years_experience": 22,
        "seniority": "22 years building unit, integration, regression, UI, and release validation programs.",
        "task_focus": "Owns test strategy, meaningful coverage, regression protection, and reproducible validation commands.",
        "description": "Creates and updates unit, integration, UI, regression, and performance tests.",
        "capabilities": ["Unit tests", "Integration tests", "UI tests", "Regression tests"],
        "handler": testing_agent
    },
    "marketing": {
        "key": "marketing",
        "name": "Marketing Agent",
        "title": "Principal Growth Strategist",
        "years_experience": 21,
        "seniority": "21 years researching markets, positioning products, shaping campaigns, and validating demand.",
        "task_focus": "Owns market research, positioning, launch messaging, campaign drafts, and customer acquisition angles.",
        "description": "Researches markets and drafts campaigns, ads, landing pages, and posts.",
        "capabilities": ["Competitor analysis", "Keyword research", "Blog posts", "Ads"],
        "handler": manager_agent
    },
    "support": {
        "key": "support",
        "name": "Support Agent",
        "title": "Principal Customer Support Lead",
        "years_experience": 21,
        "seniority": "21 years running customer support operations, triage systems, knowledge bases, and escalation loops.",
        "task_focus": "Owns ticket triage, customer-ready responses, knowledge reuse, and product escalation quality.",
        "description": "Classifies tickets, drafts responses, and escalates unresolved issues.",
        "capabilities": ["Ticket triage", "Knowledge base search", "Auto replies", "Dev ticket creation"],
        "handler": manager_agent
    },
    "designer": {
        "key": "designer",
        "name": "Designer Agent",
        "title": "Principal Product Designer",
        "years_experience": 22,
        "seniority": "22 years designing user experiences, information architecture, and interaction patterns across web and desktop products.",
        "task_focus": "Owns the UX vision, layout and interaction decisions, and hands off approved mockups for engineering to implement.",
        "description": "Creates UX mockups and design specs before implementation begins.",
        "capabilities": ["UX design", "Layout & typography", "Interaction design", "Design systems"],
        "handler": developer_agent
    },
}


def get_agent(agent_key):
    return AGENT_PROFILES.get(agent_key, AGENT_PROFILES["manager"])
