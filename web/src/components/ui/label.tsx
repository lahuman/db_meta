import type { ComponentProps } from "react"
import * as LabelPrimitive from "@radix-ui/react-label"

export function Label(props: ComponentProps<typeof LabelPrimitive.Root>) {
  return <LabelPrimitive.Root data-slot="label" {...props} />
}
