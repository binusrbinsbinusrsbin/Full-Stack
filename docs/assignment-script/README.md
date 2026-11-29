# Project assignment script

Prof. Fletcher's script for assigning students to projects based on their ranked preferences. It solves the assignment as a **min-cost flow** problem (using `networkx`), so it finds the assignment that gives the most students their highest choices while respecting each project's capacity.

**How it fits into UniFlow:** faculty clicks **Export preferences** and **Export capacities** on a course, which download the two CSVs below. Both are passed to this script, which prints each student's assigned project.

| File | What it is |
|---|---|
| `assign_students.py` | The script. The algorithm is unchanged from the original; the only change is that preferences and capacities are read from CSV files instead of being typed into the script. |
| `sample_preferences.csv` | Sample input, in the same format UniFlow's export produces. Made-up students, because this repo is public. |
| `sample_capacities.csv` | Sample capacities, in the same format UniFlow's **Export capacities** produces. Same values as the defaults written in the script. |
| `sample_output.txt` | The exact output of running the script on `sample_preferences.csv`. |

## How to run

**Requirements:** Python 3 (tested with 3.13) and `networkx` (tested with 3.7).

```bash
pip install networkx
python assign_students.py sample_preferences.csv
```

Replace `sample_preferences.csv` with the preferences file exported from UniFlow, and add the exported capacities file as a second argument. The result is printed to the terminal; to save it to a file:

```bash
python assign_students.py preferences.csv capacities.csv > output.txt
```

## Input 1: preferences CSV (exported from UniFlow)

One row per student, with a header row:

```csv
student,choice_1,choice_2,choice_3
alex.rivera@example.edu,Project1,Project2,Project3
bianca.chen@example.edu,Project1,Project3,Project4
```

| Column | Meaning | From UniFlow |
|---|---|---|
| `student` | Unique identifier for the student. Use the email: it's unique, and the professor can read it. | `users` email of `student_preference.student` |
| `choice_1` | The student's 1st choice project | `student_preference.project` where `rank = 1` |
| `choice_2` | 2nd choice | `rank = 2` |
| `choice_3` | 3rd choice | `rank = 3` |
| `choice_4` … `choice_N` | Further choices, when the course asks for more than 3 | `rank = 4` … `N` |

Rules for the export:
- Columns must be named exactly as above, in UTF-8, with a header row.
- Only students in the selected course.
- Project values must match the project names in `capacities` (Input 2) exactly, so project names must be unique within a course.
- The number of `choice_N` columns follows the course's **Preferences per student** setting (1–10, default 3). The script reads every `choice_N` column it finds.
- If a student ranked fewer projects than there are columns, the missing choice cells are empty.

## Input 2: project capacities (exported from UniFlow)

Faculty clicks **Export capacities** on the same course page, which downloads a CSV with the seats each project has left **for this course**:

```csv
project,capacity
Project1,3
Project5,0
```

| Column | Meaning |
|---|---|
| `project` | The project title, exactly as in the preferences CSV |
| `capacity` | Maximum number of students the script may place in it. `0` means the project is closed or already full. |

How UniFlow computes `capacity`: a project's capacity (set by faculty on the project page) counts students from **every** course, because a project shared with two courses is one team. So the export subtracts students already assigned to the project from other courses. A project with no capacity set gets the course's enrollment (effectively no limit).

Pass it as the second argument:

```bash
python assign_students.py preferences.csv capacities.csv
```

Without a second argument the script uses the sample values written in it (`Project1: 3`, …, `Project5: 0`), which match `sample_capacities.csv`.

## Output format

One line per student, in the same order as the CSV:

```
<student> joins <project>
```

For example, from `sample_output.txt`:

```
alex.rivera@example.edu joins Project2
bianca.chen@example.edu joins Project3
carlos.diaz@example.edu joins Project1
```

Every student appears exactly once. Because `student` is an email, each line can be matched back to a UniFlow user to create a `project_assignment` row.

## How the assignment is chosen

Each choice has a score, and the script picks the assignment with the best total score across the whole class:

| Choice | Weight in the script |
|---|---|
| 1st | -100 |
| 2nd | -66 |
| 3rd and later | -33 |

(The weights are negative because the algorithm minimises cost.) Students are only ever placed in a project they ranked. Running the script twice on the same input gives the same result.

In the sample, Project1 is ranked first by five students but only has 3 places, and Project5 is closed. So 8 of the 12 students get their 1st choice and the other 4 get their 2nd choice.

## Rules and limits

- **Every student must be placeable.** There is no "unassigned" result. If the open projects a student ranked don't have enough room, the script stops with `networkx.exception.NetworkXUnfeasible: no flow satisfies all node demands` instead of printing anything. Fix it by raising capacities or getting more choices from students.
- **Total capacity** of open projects must be at least the number of students.
- **A project that's in the preferences CSV but not in the capacities** can't receive anyone; students who ranked it get their next choice.
- **Duplicate students:** if the same `student` appears twice in the CSV, only the last row is used.
