// @vitest-environment jsdom

import {cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';

import {InstructionSourceSwitch} from './InstructionSourceSwitch';

afterEach(cleanup);

describe('InstructionSourceSwitch', () => {
  it('shows DOCX, text and Excel modes', () => {
    render(<InstructionSourceSwitch disabled={false} mode="file" onChange={vi.fn()}/>);

    expect(screen.getByText('DOCX')).toBeTruthy();
    expect(screen.getByText('Текст')).toBeTruthy();
    expect(screen.getByText('Excel')).toBeTruthy();
  });

  it('selects Excel mode', () => {
    const onChange = vi.fn();
    render(<InstructionSourceSwitch disabled={false} mode="file" onChange={onChange}/>);

    fireEvent.click(screen.getByText('Excel'));

    expect(onChange).toHaveBeenCalledWith('excel');
  });
});
