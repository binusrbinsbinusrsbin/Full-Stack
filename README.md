# UniFlow

Team project (4 people): an AI-assisted full-stack Python app built with Reflex and PostgreSQL. A capstone management platform for a faculty client that takes projects from sponsor proposal through faculty review, student preference ranking, matching, and team workspaces, for four roles: admin, faculty, student and sponsor.

**Original repo:** [vrishinjain/UniFlow-](https://github.com/vrishinjain/UniFlow-). Pull requests and reviews live there.
**Stack:** Python, Reflex (compiles to React), Starlette, PostgreSQL (Neon), SQLAlchemy, pytest

## What I owned: 20 merged PRs

**Data and reliability**
- **Schema migration** ([#127](https://github.com/vrishinjain/UniFlow-/pull/127)): additive migration adding preference-slot and capacity columns and a `project_links` table, with rollback notes. Tested on a separate Neon branch before production.
- **Database connection reliability** ([#126](https://github.com/vrishinjain/UniFlow-/pull/126)): time limits and retries on sign-in lookups, and recycling of idle connections, so a dropped database connection no longer hangs sign-in.
- **Dependency fix** ([#105](https://github.com/vrishinjain/UniFlow-/pull/105)): traced broken generated JavaScript to mismatched Reflex package versions in `requirements.txt`; cut it down to direct dependencies and pinned Reflex and its component packages to one range (`>=0.10.0,<0.11`), which got the develop branch loading again.

**Admin**
- **Reporting dashboard** ([#132](https://github.com/vrishinjain/UniFlow-/pull/132)): admin-only page with five read-only reports (including overdue tickets and students missing required work), each with CSV export protected against spreadsheet formula injection, and pytest tests against a Postgres test database.
- **User approval** ([#27](https://github.com/vrishinjain/UniFlow-/pull/27), [#28](https://github.com/vrishinjain/UniFlow-/pull/28)): approved-users list, and bulk approval from an uploaded email file.
- **Admin page** ([#23](https://github.com/vrishinjain/UniFlow-/pull/23)) and removal of the program admin role ([#106](https://github.com/vrishinjain/UniFlow-/pull/106)).

**Students, faculty and sponsors**
- **Preference slots and capacity** ([#129](https://github.com/vrishinjain/UniFlow-/pull/129)): per-course limits on how many projects a student can rank (1–10), project capacity shared across courses, and updates to the assignment script.
- **Faculty Courses page** ([#73](https://github.com/vrishinjain/UniFlow-/pull/73)): course list, adding courses, and bulk student enrollment from a text file.
- **Sponsor features**: project submission ([#52](https://github.com/vrishinjain/UniFlow-/pull/52)), project list ([#54](https://github.com/vrishinjain/UniFlow-/pull/54)), and up to five validated, labeled links per project ([#128](https://github.com/vrishinjain/UniFlow-/pull/128)).

**Team workspaces**
- **Team chat** ([#124](https://github.com/vrishinjain/UniFlow-/pull/124)): per-project chat with permission rules, polling, message deletion, rate limits and permission tests.
- **Workspace improvements**: larger Board/Chat tabs with Chat open by default ([#130](https://github.com/vrishinjain/UniFlow-/pull/130)); workspace links for faculty and admins, and "My projects" renamed "Course projects" for students ([#125](https://github.com/vrishinjain/UniFlow-/pull/125)); a reflex.lock fix ([#123](https://github.com/vrishinjain/UniFlow-/pull/123)).

**Sign-in**
- **Login** ([#20](https://github.com/vrishinjain/UniFlow-/pull/20)) and a front-end fix that removed an unused sign-in card and sends signed-in users to their role's page ([#26](https://github.com/vrishinjain/UniFlow-/pull/26)).

## Engineering notes

- **Code review that mattered:** a teammate reviewing #132 caught that CSV cells starting with a tab or carriage return could still run as spreadsheet formulas. I fixed it and added tests for those cases.
- **Debugging a silent version mismatch:** the Reflex mismatch in #105 didn't fail at import time. It showed up as broken generated JavaScript and worker crashes, so the fix was tracing it back to the dependency file instead of the code.
- **Safe database changes:** dev, test and production ran as separate Neon branches, so migrations like #127 were tested on a copy first.
- **How we worked:** every change went through a pull request reviewed by a teammate. I used agentic Claude and Reflex Build for parts of my work and reviewed every AI-generated diff before merge.

## What I'd improve next

Add CI that installs from `requirements.txt` and runs the tests on every PR, move session state to Redis so the app can scale past one server, and adopt a migration tool instead of hand-ordered SQL files.



## Running Tests

This project uses pytest for automated testing.

### 1. Install Dependencies

Open a terminal in the project folder and run:

```bash
python -m pip install -r requirements.txt
```

### 2. Configure the Test Database

Tests require a separate Neon test database.

Before running tests, confirm that the database URL belongs to the approved test branch, not the production database.

Set the `TEST_DATABASE_URL` environment variable.

**Mac / Linux:**

```bash
export TEST_DATABASE_URL='YOUR_TEST_DATABASE_URL'
```

**Windows PowerShell:**

```powershell
$env:TEST_DATABASE_URL = 'YOUR_TEST_DATABASE_URL'
```

Replace `YOUR_TEST_DATABASE_URL` with the actual connection string for the approved test database.

Never commit database passwords or connection strings to GitHub.

### 3. Run All Tests

Run the following command from the project root:

```bash
python -m pytest
```

### 4. Run a Specific Test

To run the initial pytest setup test:

```bash
python -m pytest tests/test_pytest_setup.py -v
```

### 5. Test Database Safety

The pytest configuration in `tests/conftest.py` checks that:

- `TEST_DATABASE_URL` is configured.
- The database URL is valid.
- `TEST_DATABASE_URL` is different from `REFLEX_DB_URL` when the application URL is available.

Tests stop if these checks fail.

These checks do not independently verify the Neon branch identity. Always confirm that the test URL belongs to the approved isolated test database before running database tests.

### 6. Test Fixtures

Shared test fixtures are maintained in `tests/conftest.py`.

Database fixtures should use only `TEST_DATABASE_URL` and clean up temporary test data after each test.

Application services that create their own database connections and commit transactions should not be used with rollback-only fixtures unless they are explicitly configured for safe test isolation.
