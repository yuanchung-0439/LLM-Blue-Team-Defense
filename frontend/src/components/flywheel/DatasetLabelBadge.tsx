import type { DatasetLabel } from "@/api/flywheel"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"

export function DatasetLabelBadge({ label }: { label: DatasetLabel }) {
  return <DecisionBadge action={label === "attack" ? "block" : "allow"} label={label} size="sm" />
}
