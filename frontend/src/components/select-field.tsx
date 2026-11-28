"use client";

import * as Select from "@radix-ui/react-select";
import { useId } from "react";
import { ArrowRight, CheckCircle } from "@/lib/icons";

type SelectFieldProps = {
  label: string;
  value: string;
  options: readonly { value: string; label: string }[];
  onChange: (value: string) => void;
};

// Radix reserves the empty string for an unselected value.
const valuePrefix = "option:";

export function SelectField({ label, value, options, onChange }: SelectFieldProps) {
  const id = useId();
  const labelId = `${id}-label`;

  return (
    <div className="select-field">
      <label id={labelId} htmlFor={id}>{label}</label>
      <Select.Root
        value={valuePrefix + value}
        onValueChange={(selected) => onChange(selected.slice(valuePrefix.length))}
      >
        <Select.Trigger id={id} aria-labelledby={labelId} className="select-trigger">
          <span className="select-value">
            <Select.Value>{options.find((option) => option.value === value)?.label}</Select.Value>
          </span>
          <Select.Icon className="select-arrow" aria-hidden="true">
            <ArrowRight size={14} />
          </Select.Icon>
        </Select.Trigger>
        <Select.Portal>
          <Select.Content
            position="popper"
            align="start"
            sideOffset={6}
            collisionPadding={12}
            className="select-content"
          >
            <Select.Viewport className="select-viewport">
              {options.map((option) => (
                <Select.Item
                  key={option.value}
                  value={valuePrefix + option.value}
                  className="select-option"
                >
                  <Select.ItemText>{option.label}</Select.ItemText>
                  <Select.ItemIndicator className="select-indicator">
                    <CheckCircle size={14} />
                  </Select.ItemIndicator>
                </Select.Item>
              ))}
            </Select.Viewport>
          </Select.Content>
        </Select.Portal>
      </Select.Root>
    </div>
  );
}
