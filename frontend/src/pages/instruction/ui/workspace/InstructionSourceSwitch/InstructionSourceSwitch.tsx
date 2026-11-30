import {Segmented} from 'antd';
import {FileSpreadsheet, FileText, TextCursorInput} from 'lucide-react';

import type {InstructionInputMode} from '../../../model/types';

type InstructionSourceSwitchProps = {
  disabled: boolean;
  mode: InstructionInputMode;
  onChange: (mode: InstructionInputMode) => void;
  className?: string;
};

export function InstructionSourceSwitch({
  className,
  disabled,
  mode,
  onChange,
}: InstructionSourceSwitchProps) {
  return (
    <Segmented
      className={className}
      disabled={disabled}
      onChange={(value) => onChange(value as InstructionInputMode)}
      options={[
        {icon: <FileText size={16}/>, label: 'DOCX', value: 'file'},
        {icon: <TextCursorInput size={16}/>, label: 'Текст', value: 'text'},
        {icon: <FileSpreadsheet size={16}/>, label: 'Excel', value: 'excel'},
      ]}
      value={mode}
    />
  );
}
