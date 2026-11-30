// @vitest-environment jsdom

import {cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, describe, expect, it, vi} from 'vitest';

import type {DescriptionBatchStatus} from '../../../api/types';
import {ExcelDescriptionWorkspace} from './ExcelDescriptionWorkspace';

afterEach(cleanup);

const baseProps = {
  batch: null as DescriptionBatchStatus | null,
  error: null as string | null,
  file: null as File | null,
  isDownloading: false,
  isStarting: false,
  isStopping: false,
  onDownload: vi.fn(),
  onNewFile: vi.fn(),
  onProductTypeChange: vi.fn(),
  onRetry: vi.fn(),
  onSelectFile: vi.fn(),
  onSelectInputMode: vi.fn(),
  onStart: vi.fn(),
  onStop: vi.fn(),
  productType: 'medicine' as const,
};

describe('ExcelDescriptionWorkspace', () => {
  it('shows Excel constraints and starts only after a file is selected', () => {
    const {rerender} = render(<ExcelDescriptionWorkspace {...baseProps}/>);

    expect(screen.getByText(/XLS или XLSX/)).toBeTruthy();
    expect(screen.getByText(/до 10 МБ/)).toBeTruthy();
    expect(screen.getByText(/до 1000 строк/)).toBeTruthy();
    expect(screen.getByText('1 · id')).toBeTruthy();
    expect(screen.getByText('2 · разметка')).toBeTruthy();
    expect(screen.getByText('3 · нужен рецепт')).toBeTruthy();
    expect(screen.getByText(/только «Да» или «Нет»/)).toBeTruthy();
    expect(screen.getByText('Лекарственные препараты')).toBeTruthy();
    expect(screen.getByText('Нелекарственные препараты')).toBeTruthy();
    expect((screen.getByRole('button', {name: 'Начать генерацию'}) as HTMLButtonElement).disabled).toBe(true);

    rerender(<ExcelDescriptionWorkspace {...baseProps} file={new File(['rows'], 'products.xlsx')}/>);
    expect((screen.getByRole('button', {name: 'Начать генерацию'}) as HTMLButtonElement).disabled).toBe(false);
  });

  it('shows progress, stop and partial-result download', () => {
    const running: DescriptionBatchStatus = {
      job_id: 'job-1',
      status: 'running',
      total: 10,
      processed: 4,
      success: 3,
      errors: 1,
      can_download: false,
      failure_reason: null,
    };
    const {rerender} = render(
      <ExcelDescriptionWorkspace {...baseProps} batch={running} file={new File(['rows'], 'products.xlsx')}/>,
    );

    expect(screen.getByText('Обработано 4 из 10')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', {name: 'Остановить'}));
    expect(baseProps.onStop).toHaveBeenCalled();

    rerender(<ExcelDescriptionWorkspace
      {...baseProps}
      batch={{...running, status: 'stopped', can_download: true}}
      file={new File(['rows'], 'products.xlsx')}
    />);
    expect(screen.getByText(/только завершенные строки/)).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Скачать Excel'})).toBeTruthy();
    expect(screen.getByRole('button', {name: 'Выбрать новый файл'})).toBeTruthy();
  });
});
