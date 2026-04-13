# OpenTax

OpenTax is a public repo of reusable tax skills.

To use a skill, copy `skills/<skill-name>` into a compatible OpenClaw or Claude skills directory.

## Included skill

- `tax-deadline-calculator` - calculates Japanese tax filing deadlines from a base date and rule, with holiday roll-forward logic.

## Requirements

- Python 3.10+

## Usage example

```bash
python3.10 skills/tax-deadline-calculator/scripts/tax_deadline_calculator.py 2025-11-01 "2ヶ月以内"
```
