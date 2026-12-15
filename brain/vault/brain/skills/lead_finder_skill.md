# Lead Finder Skill (from Samyrrrrrr990/openleads)

## Core Philosophy
- Give it your website/offer, get your customers.
- Open-source lead finder that labels every email by how it was found.
- Watches for buying signals.
- Runs locally, no API keys required.
- Free Apollo and Hunter alternative.

## Patterns for Vikram
- Source: Hiring posts, podcast agencies, marketing agencies, UGC/ecom brands.
- Geography: US, UK, AU, CA, Switzerland, EU.
- Label every lead by source (hiring post / podcast agency / marketing agency / UGC brand / ecom brand).
- Verify MX records before saving email (deliverability check).
- Strict dedupe against Master Tracker (Email Tracker, Application/Forms Tracker, Sales Pipeline tabs).
- Target: 100 qualified, MX-verified emails per run.
- No international credit card — free/no-card tools only.

## Output Schema
Lead ID, Company, Contact Name, Email, Country, Source, Status, Follow-up count, Next Follow-up date, Notes.
