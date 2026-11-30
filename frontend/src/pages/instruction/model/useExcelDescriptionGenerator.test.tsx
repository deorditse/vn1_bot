// @vitest-environment jsdom

import {act, renderHook} from '@testing-library/react';
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';

import type {DescriptionBatchStatus} from '../api/types';
import {useExcelDescriptionGenerator} from './useExcelDescriptionGenerator';

const startBatch = vi.fn();
const getBatchStatus = vi.fn();
const stopBatch = vi.fn();
const downloadBatch = vi.fn();

vi.mock('../api/instructionApi', () => ({
  useCancelDescriptionBatchMutation: () => [stopBatch, {isLoading: false}],
  useDownloadDescriptionBatchResultMutation: () => [downloadBatch, {isLoading: false}],
  useLazyGetDescriptionBatchStatusQuery: () => [getBatchStatus],
  useStartDescriptionBatchMutation: () => [startBatch, {isLoading: false}],
}));

function requestResult<T>(value: T) {
  return {unwrap: vi.fn().mockResolvedValue(value)};
}

function status(overrides: Partial<DescriptionBatchStatus> = {}): DescriptionBatchStatus {
  return {
    job_id: 'job-1',
    status: 'running',
    total: 10,
    processed: 2,
    success: 2,
    errors: 0,
    can_download: false,
    failure_reason: null,
    ...overrides,
  };
}

describe('useExcelDescriptionGenerator', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    startBatch.mockReset();
    getBatchStatus.mockReset();
    stopBatch.mockReset();
    downloadBatch.mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('starts a batch and polls until it is completed', async () => {
    const file = new File(['rows'], 'products.xlsx', {
      type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    });
    startBatch.mockReturnValue(requestResult(status({processed: 0, success: 0})));
    getBatchStatus
      .mockReturnValueOnce(requestResult(status({processed: 5, success: 4, errors: 1})))
      .mockReturnValueOnce(requestResult(status({
        status: 'completed',
        processed: 10,
        success: 9,
        errors: 1,
        can_download: true,
      })));

    const {result} = renderHook(() => useExcelDescriptionGenerator({pollIntervalMs: 1000}));

    act(() => result.current.selectFile(file));
    await act(async () => result.current.start());

    expect(startBatch).toHaveBeenCalledWith({
      file,
      productType: 'medicine',
      nonMedicineCategory: undefined,
    });
    expect(result.current.batch?.processed).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.batch?.processed).toBe(5);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.batch?.status).toBe('completed');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(getBatchStatus).toHaveBeenCalledTimes(2);
  });

  it('continues polling after a transient status error', async () => {
    const file = new File(['rows'], 'products.xlsx');
    startBatch.mockReturnValue(requestResult(status({processed: 0, success: 0})));
    getBatchStatus
      .mockReturnValueOnce({unwrap: vi.fn().mockRejectedValue(new Error('network'))})
      .mockReturnValueOnce(requestResult(status({
        status: 'completed',
        processed: 10,
        success: 10,
        can_download: true,
      })));

    const {result} = renderHook(() => useExcelDescriptionGenerator({pollIntervalMs: 1000}));
    act(() => result.current.selectFile(file));
    await act(async () => result.current.start());

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.error).toBe('network');

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(result.current.batch?.status).toBe('completed');
    expect(result.current.error).toBeNull();
  });

  it('requests stop and keeps the returned terminal status', async () => {
    const file = new File(['rows'], 'products.xls', {type: 'application/vnd.ms-excel'});
    startBatch.mockReturnValue(requestResult(status({processed: 0, success: 0})));
    stopBatch.mockReturnValue(requestResult(status({
      status: 'stopped',
      processed: 3,
      success: 2,
      errors: 1,
      can_download: true,
    })));

    const {result} = renderHook(() => useExcelDescriptionGenerator());
    act(() => result.current.selectFile(file));
    await act(async () => result.current.start());
    await act(async () => result.current.stop());

    expect(stopBatch).toHaveBeenCalledWith({jobId: 'job-1'});
    expect(result.current.batch?.status).toBe('stopped');
    expect(result.current.batch?.processed).toBe(3);
  });

  it('rejects unsupported or oversized files', () => {
    const {result} = renderHook(() => useExcelDescriptionGenerator());

    act(() => result.current.selectFile(new File(['x'], 'products.csv', {type: 'text/csv'})));
    expect(result.current.file).toBeNull();
    expect(result.current.error).toContain('XLS');

    const oversized = new File(['x'], 'products.xlsx');
    Object.defineProperty(oversized, 'size', {value: 10 * 1024 * 1024 + 1});
    act(() => result.current.selectFile(oversized));
    expect(result.current.file).toBeNull();
    expect(result.current.error).toContain('10 МБ');
  });
});
