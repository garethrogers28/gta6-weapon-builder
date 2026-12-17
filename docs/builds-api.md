# Builds API

`POST /builds/evaluate` works out what the evidence establishes about a
customised weapon. It applies the rules in
[database-design.md](database-design.md). Builds are never saved: the frontend
sends the current selections each time, and nothing is written to the
database.

Start the backend as described in the [README](../README.md). The interactive
docs at `http://127.0.0.1:8000/docs` describe the same request and response.

## Request

```json
{
  "weapon_id": 1,
  "attachment_ids": [3, 7],
  "version_id": null,
  "platform_id": null
}
```

| Field | Meaning |
|---|---|
| `weapon_id` | Required. A weapon confirmed for the request, as listed by `GET /catalogue/weapons`. |
| `attachment_ids` | The selected attachments, in any order. Optional; an empty list means no attachments. At most 50, as a request-size safeguard, not a claim about the game. |
| `version_id` | Optional. Only use evidence that applies to this game version. |
| `platform_id` | Optional. Only use evidence that applies to this platform. |

Values must be whole numbers, not text: `"5"` is rejected. Unrecognised
fields are rejected, so a misspelt field is reported rather than ignored.

Each selected attachment must be marked `"selectable": true` in
`GET /catalogue/weapons/{weapon_id}`. A build may include at most one option
per established `category.name`. Omit that category's attachment ID for
**Default**. This rule applies independently to each build in a comparison.
Selecting different categories is not evidence that the whole set fits.

## Errors

| Status | When |
|---|---|
| `404` | `weapon_id` is not a confirmed weapon for the request. |
| `422` | The request is malformed; an attachment is selected twice; two selections share an established category; a version or platform ID is not verified; or an attachment is unknown or not individually selectable. Selections are never silently dropped. |
| `503` | The database has not been created, or the MetaForge snapshot exists but is unreadable or has an invalid structure. A missing snapshot instead leaves imported attachments without a category unselectable. |

Our own errors have a text `detail`. Badly formed requests use FastAPI's list
form, for example:

```json
{ "detail": [{ "loc": ["body", "attachment_ids"], "msg": "Value error, attachment 3 was selected more than once", "type": "value_error" }] }
```

## Combination status

Every response has a `combination` describing the selected attachments as a
whole:

| `status` | `label` | Meaning |
|---|---|---|
| `no_attachments` | No attachments selected | The base ratings are shown. |
| `single_attachment` | Confirmed compatible | One individually confirmed attachment. |
| `single_attachment_community` | Community-reported compatible | One attachment that only MetaForge reports as compatible. `reason` is "Reported compatible by MetaForge; not verified in game". Ratings are community estimates where possible, otherwise Data unavailable. |
| `combination_verified` | Combination verified | Verified evidence confirms this exact set of attachments is compatible. |
| `combination_not_verified` | Combination not verified | This exact combination is not verified. `reason` says why, for example "No compatibility record for this exact combination", "Not yet reviewed", "Values vary or conflict" or "Combination reported by MetaForge only; not verified in game". |
| `combination_not_possible` | Not possible in game | Verified evidence shows this exact combination is incompatible. |

The combination's `evidence` is the compatibility evidence for the exact set,
when there is a set.

`build_valid` is `false` only for `combination_not_possible`. An unverified
combination can still be explored. Its stats have no verified results, but
may have community estimates.

## Ratings

There is one entry in `ratings` for each of the weapon's stats, in the same
order as the weapon's base ratings. Each entry has:

- `base_rating`: the base rating, exactly as `GET /catalogue/weapons/{weapon_id}` returns it.
- `available`, `value` and `reason`: the rating with the selected attachments.
- `value_source`, which says where the value came from:
  - `base_rating`: no attachments are selected, or a verified effect says the stat is unchanged.
  - `recorded_final_rating`: the rating a source records with these attachments fitted.
  - `calculated`: the backend added a verified change to the base rating. The game itself does not display this number, so `display_value` is `null`.
  - `community_estimate`: a community estimate from MetaForge notes. See [Community estimates](#community-estimates).
- `effect_kind`: the kind of effect used, or `null`.
- `verification`: `"verified"`, `"community"` or `null`. It is `"community"` for a community-sourced base rating or a community estimate, never `"verified"`.
- `community_scale`, `change_from_base`, `community_changes`: set for community estimates (see below), otherwise `null`, `null` and `[]`.
- `displayed_change`: for a `numeric_change` effect, the change exactly as a source records it, with whether its scale and calculation method are verified. It is shown even when it cannot be applied.
- `evidence`: the effect's sources, or the base rating's sources when no attachments are selected.

### How each rating is worked out

| Situation | Result |
|---|---|
| No attachments selected | The base rating, verified or community sourced. |
| `single_attachment_community` | A community estimate where possible, otherwise Data unavailable: "Attachment compatibility is community sourced; effects are not applied". |
| `combination_not_possible` | Data unavailable: "Not possible in game". |
| `combination_not_verified` | A community estimate where possible, otherwise Data unavailable: "Combination not verified". Verified effects for individual attachments are never added together. |
| No effect recorded for the exact set | Data unavailable: "Effect not yet researched". A missing effect never means unchanged. |
| An effect of kind `unknown` | Data unavailable: "Effect reviewed; not established". |
| An effect that is unreviewed, disputed, conflicting or scoped to another version or platform | Data unavailable, with the evidence reason. |
| `final_rating` | The recorded rating, exactly as displayed. |
| `unchanged` | The base rating, but only when the base rating is verified and the effect was recorded against a base rating that is currently verified. |
| `numeric_change` | Calculated only when every rule below is met. Otherwise Data unavailable, with the displayed change still shown. |

A change is added to the base rating only when:

1. All the sources for the change record the same number, scale, method and base rating. Otherwise: "Sources record different changes, scales, methods or base ratings".
2. The change's scale is verified. Otherwise: "Scale not verified".
3. The calculation method (`add_to_base`) is recorded and its evidence is verified. Otherwise: "Calculation method not established".
4. The base rating is verified. Otherwise: "Base rating not verified".
5. The base rating is a number on the same verified scale, with its sources agreeing on the number and scale. Otherwise: "Base rating is not a verified number on the same scale".
6. The change was recorded against a base rating that is currently verified. Otherwise: "Effect was recorded against a base rating that is not currently verified".
7. The result can be worked out exactly with Python's `Decimal`. Otherwise: "The result cannot be calculated exactly".

### Community estimates

When a stat has no verified result and its base rating is a MetaForge value
on a documented community scale, the backend adds together the numerical
changes in the selected modifications' weapon-specific MetaForge notes. The
full rules are in
[database-design.md](database-design.md#community-sourced-information).

- The response has `community_estimate`: `null` when no estimate was
  attempted, otherwise `{"complete": true, "reason": null}` or
  `{"complete": false, "reason": "No numerical MetaForge effect for ?"}`.
  When incomplete, every estimated stat is Data unavailable with that reason.
- An estimated rating has `value_source: "community_estimate"`,
  `verification: "community"`, the base rating's `evidence`, a
  `community_scale`, and `change_from_base` with an explicit sign (`"0"`
  when there is no change). `community_changes` lists each modification
  whose note mentions the stat: `attachment_id`, `attachment_name`, `change`
  and the original `note`.
- An estimate outside the documented scale is Data unavailable with the
  reason "Calculated estimate exceeds the supported rating range." It still
  lists its `community_changes`.

## Example response

A single attachment whose verified change of `+1.25` is added to a base
rating of `12.50`. The values are fictional, and evidence lists are shortened
to `[…]`. Each evidence entry has the shape shown in
[catalogue-api.md](catalogue-api.md).

```json
{
  "weapon_id": 1,
  "selected_attachments": [
    {
      "attachment_id": 3,
      "name": "Fictional Grip",
      "compatibility": "confirmed",
      "selectable": true,
      "reason": null,
      "name_evidence": […],
      "compatibility_evidence": […]
    }
  ],
  "combination": {
    "status": "single_attachment",
    "label": "Confirmed compatible",
    "reason": null,
    "evidence": […]
  },
  "build_valid": true,
  "ratings": [
    {
      "stat_id": 1,
      "stat_name": "Fictional Damage",
      "base_rating": {
        "stat_id": 1,
        "stat_name": "Fictional Damage",
        "available": true,
        "value": {
          "presentation": "value",
          "display_text": "12.50",
          "display_value": "12.50",
          "numeric_value": "12.50",
          "scale_id": 1,
          "numbers_and_scales_agree": true,
          "scale_verified": true,
          "scale_description": "Fictional 0-100 scale"
        },
        "reason": null,
        "evidence": […]
      },
      "available": true,
      "value": {
        "presentation": "value",
        "display_text": "13.75",
        "display_value": null,
        "numeric_value": "13.75",
        "scale_id": 1,
        "numbers_and_scales_agree": true,
        "scale_verified": true,
        "scale_description": "Fictional 0-100 scale"
      },
      "value_source": "calculated",
      "reason": null,
      "effect_kind": "numeric_change",
      "displayed_change": {
        "display_text": "+1.25",
        "details_agree": true,
        "change_value": "1.25",
        "scale_id": 1,
        "scale_verified": true,
        "scale_description": "Fictional 0-100 scale",
        "calculation_method": "add_to_base",
        "method_verified": true,
        "method_evidence": […]
      },
      "evidence": […]
    }
  ]
}
```

## Compare two builds

`POST /builds/compare` accepts two selections and **one** optional game version
and platform. For example, using fictional IDs:

```json
{
  "build_a": {"weapon_id": 1, "attachment_ids": [3]},
  "build_b": {"weapon_id": 1, "attachment_ids": []},
  "version_id": null,
  "platform_id": null
}
```

Each selection uses the evaluation validation rules above. IDs may be the same
across builds. Per-build scope fields are rejected. The same `404`, `422` and
`503` errors apply. The endpoint evaluates both builds against one database
snapshot without saving them.

The response contains `build_a` and `build_b` (each with `weapon_id`,
`selected_attachments`, `combination`, `build_valid` and `community_estimate`), `comparison_valid`,
and `stats`. An incompatible combination returns HTTP 200 with
`comparison_valid: false`, the combination explanation and no differences or
winners. An unverified combination can be explored but yields no comparable
ratings. Valid selections do not guarantee that any stat is comparable.

Each `stats` entry has:

| Field | Meaning |
|---|---|
| `stat_id`, `stat_name` | Catalogue stat identity and display label. Only the ID is used to match ratings. |
| `rating_a`, `rating_b` | Evaluated rating objects as above, including base, effect and method sources, or `null` for an absent stat. `value_source` distinguishes calculated from displayed ratings. |
| `difference` | Calculated A minus B as decimal text, `"0"` for equality or `null` when unavailable. Never inferred from a bar or a displayed change alone. |
| `difference_a`, `difference_b` | Each build's value relative to the other (A − B and B − A) with an explicit sign, for example `"-0.2"` and `"+0.2"`. Both `"0"` for equality and `null` whenever `difference` is `null`. Exact decimal text. |
| `winner` | `"A"`, `"B"`, `"No difference"` or `null`. Applies only to this stat. |
| `higher_build` | `"A"` or `"B"` for a non-zero community comparison: which build has the numerically higher value. Ordering only, not a claim that higher is better. `null` for verified comparisons, equal values and unavailable comparisons. |
| `better_direction` | `"higher"` or `"lower"` when used to declare a winner, otherwise `null`. |
| `scale_evidence`, `direction_evidence` | Source objects for the shared scale and direction when used, otherwise `null`. |
| `community_scale` | Separate community provenance: `field`, `unit` (`points_out_of_10` or `rounds`) and `source_url`. Otherwise `null`. Never a verified scale record. |
| `reason` | Why a difference or winner is unavailable, otherwise `null`. Each rating also retains its own reason. |

Verified ratings require the same verified scale record. Separately, two
community values (base ratings or community estimates) must have matching importer field identities and
[documented MetaForge scales](database-design.md#community-sourced-information).
The API preserves both original rating sources and returns the guide URL in
`community_scale`, not `scale_evidence`. Community comparisons never declare
A or B better. Mixed verification tiers, disputed values and missing scales
yield a `null` difference and an explanation; no fallback is attempted. Differences
reuse the evaluator's exact Decimal arithmetic (100 digits, no rounding).
Unknown or out-of-scope direction leaves a nonzero difference visible but
prevents a winner. Equal comparable values need no direction. A positive
difference means A is larger, not necessarily better. No overall winner is returned.

## Browser access (CORS)

The local Vite development addresses may send this `POST` request with a
`Content-Type: application/json` header. See "Browser access (CORS)" in
[catalogue-api.md](catalogue-api.md).
