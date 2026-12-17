# GTA 6 Weapon Builder: development guidelines

These guidelines apply to every stage of the project.

## Project context

- **Frontend:** React with Vite, written in JavaScript, styled with plain CSS, in `frontend/`.
- **Backend:** Python with FastAPI and Pydantic, in `backend/`.
- **Database:** SQLite holds the game catalogue and its evidence only. User builds exist only in frontend memory. There are no user accounts or saved builds.
- **Database design:** see [docs/database-design.md](../docs/database-design.md).

## Data accuracy

- Use genuine GTA 6 information only where evidence exists: either verified evidence, or approved community information from MetaForge.
- Information has three display states: "Verified in-game", "Community sourced — MetaForge" and "Data unavailable". See "Community-sourced information" in [docs/database-design.md](../docs/database-design.md).
- Never mark community information as verified. Verified evidence takes precedence, rejected evidence stays excluded, and conflicting information is never silently resolved.
- Only compare matching MetaForge values on documented community scales. Never mix verified and community values, infer winners from magnitude, or use community data to confirm combinations.
- Customised ratings may be estimated from MetaForge's numerical weapon-specific effect notes, added together as the project owner observed in gameplay. Label them as community estimates, never as verified, and never let them replace verified results. If any selected modification has no numerical note, or an estimate falls outside the documented scale, show the stat as unavailable rather than rounding, clamping or guessing.
- Never invent weapons, categories, statistics, attachments or attachment effects.
- Never assume GTA 5 information applies to GTA 6.
- Every fact must be traceable to its own evidence record.
- Never present unverified information as confirmed GTA 6 information.
- Show "Data unavailable" where information is neither verified nor approved community information. Missing information never means zero or unchanged.

## 1. Keep it simple

- Avoid premature abstractions.
- Do not introduce unnecessary design patterns, layers, classes or services.
- Prefer straightforward, readable solutions.
- Only introduce additional complexity when there is a clear requirement.
- Do not build functionality for hypothetical future requirements.

## 2. Naming and code quality

- Use clear, descriptive and consistent naming.
- Variable, function, class and file names should communicate their purpose.
- Avoid vague names and unnecessary abbreviations.
- Follow established Python and JavaScript naming conventions.
- Keep functions focused and reasonably small.

## 3. Code organisation

- Keep frontend and backend responsibilities separate.
- Do not duplicate business logic between React and FastAPI.
- Keep database access, validation and business logic appropriately organised.
- Avoid creating files or folders without a clear purpose.

## 4. Readability

- Write code that a developer with a developing understanding of Python and JavaScript can follow.
- Prefer clarity over clever or overly compact solutions.
- Avoid unnecessarily complex comprehensions, chained expressions and nested logic.
- Add comments where they explain why something is necessary, not simply what the code does.

## 5. Validation and error handling

- Validate incoming data appropriately.
- Handle missing, unknown and invalid information explicitly.
- Never silently substitute missing data with defaults that could misrepresent GTA 6 information.
- Provide useful error messages.
- Do not hide errors or silently ignore failures.

## 6. Testing

- Write meaningful tests for important business rules.
- Test normal scenarios, missing information, invalid input and conflicting evidence.
- Do not write tests that simply confirm mocked or invented GTA 6 data.
- Keep tests readable and understandable.

## 7. Dependencies

- Avoid unnecessary packages and dependencies.
- Prefer Python's standard library when it is sufficient.
- Explain why a new dependency is required before introducing it.

## 8. Explain your work

- Before implementing a task, briefly explain your intended approach.
- Explain important technical decisions in plain English.
- Identify any assumptions or uncertainties.
- Never invent GTA 6 information to make a feature appear complete.

## 9. Development process

- Work incrementally.
- Only implement the specific task that has been approved.
- Do not move on to additional features without permission.
- Do not modify unrelated files.
- Do not overwrite existing working functionality unnecessarily.
- Stop after completing each requested milestone and explain what changed.

## 10. Teaching approach

- The project owner wants to understand the code, not simply receive a finished application.
- Explain new concepts when introducing them.
- Do not generate large amounts of code without explaining the important parts.
- Where appropriate, let the project owner attempt straightforward implementation tasks before providing the solution.
