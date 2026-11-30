import {Button} from 'antd';
import {Square} from 'lucide-react';
import {Suspense} from 'react';

import dancingCat from '@shared/assets/dancing-cat.gif';
import {AnimatedLoader} from '@shared/ui';
import {Page} from '@widgets/Page';
import {useExcelDescriptionGenerator} from '../../model/useExcelDescriptionGenerator';
import {useInstructionGenerator} from '../../model/useInstructionGenerator';
import {InstructionMarkupResults, InstructionMarkupResultsSkeleton, InstructionResultsSkeleton} from '../results';
import {InstructionAiSummary, InstructionAiSummarySkeleton} from '../summary';
import {ExcelDescriptionWorkspace, InstructionWorkspace} from '../workspace';
import styles from './InstructionPage.module.less';

const InstructionPage = () => {
    const {
        aiDescription,
        copiedBlock,
        error,
        file,
        generationOptions,
        hasInstructionSource,
        inputMode,
        instruction,
        instructionText,
        isAiDescriptionLoading,
        isFileUploading,
        isInstructionLoading,
        isLoading,
        markupBlocks,
        cancelGeneration,
        convert,
        copyText,
        generateDescriptionOnly,
        removeSelectedFile,
        resetInstruction,
        selectInputMode,
        selectFile,
        updateInstructionText,
        updateGenerationOptions,
    } = useInstructionGenerator();
    const {
        batch: excelBatch,
        error: excelError,
        file: excelFile,
        isDownloading: isExcelDownloading,
        isStarting: isExcelStarting,
        isStopping: isExcelStopping,
        nonMedicineCategory: excelCategory,
        productType: excelProductType,
        download: downloadExcel,
        reset: resetExcel,
        selectFile: selectExcelFile,
        setNonMedicineCategory: setExcelCategory,
        setProductType: setExcelProductType,
        start: startExcel,
        stop: stopExcel,
    } = useExcelDescriptionGenerator();

    const isExcelMode = inputMode === 'excel';
    const hasResults = Boolean(instruction || aiDescription);
    const isInstructionSkeletonVisible = !instruction && generationOptions.instruction && (isFileUploading || isInstructionLoading);
    const isAiDescriptionSkeletonVisible = !aiDescription && (isAiDescriptionLoading || (generationOptions.aiDescription && isFileUploading));
    const isAiDescriptionBlockVisible = Boolean(instruction || aiDescription || isAiDescriptionSkeletonVisible);
    const isResultsVisible = !isExcelMode && (hasResults || isInstructionSkeletonVisible || isAiDescriptionSkeletonVisible);

    return (
        <Page className={styles.resultsArea}>
            {isExcelMode ? (
                <ExcelDescriptionWorkspace
                    batch={excelBatch}
                    error={excelError}
                    file={excelFile}
                    isDownloading={isExcelDownloading}
                    isStarting={isExcelStarting}
                    isStopping={isExcelStopping}
                    nonMedicineCategory={excelCategory}
                    onDownload={downloadExcel}
                    onNewFile={resetExcel}
                    onNonMedicineCategoryChange={setExcelCategory}
                    onProductTypeChange={setExcelProductType}
                    onRetry={startExcel}
                    onSelectFile={selectExcelFile}
                    onSelectInputMode={selectInputMode}
                    onStart={startExcel}
                    onStop={stopExcel}
                    productType={excelProductType}
                />
            ) : (
                <InstructionWorkspace
                    error={error}
                    file={file}
                    generationOptions={generationOptions}
                    hasInstructionSource={hasInstructionSource}
                    inputMode={inputMode}
                    instructionText={instructionText}
                    instructionReady={hasResults}
                    isLoading={isLoading}
                    onConvert={convert}
                    onOptionsChange={updateGenerationOptions}
                    onRemoveFile={removeSelectedFile}
                    onReset={resetInstruction}
                    onSelectInputMode={selectInputMode}
                    onSelectFile={selectFile}
                    onTextChange={updateInstructionText}
                />
            )}

            {isResultsVisible && (
                <Suspense
                    fallback={(
                        <InstructionResultsSkeleton
                            title={generationOptions.instruction ? 'Разметка инструкции' : 'ИИ-описание'}
                        />
                    )}
                >
                    {isInstructionSkeletonVisible && <InstructionMarkupResultsSkeleton />}
                    {instruction && (
                        <InstructionMarkupResults blocks={markupBlocks} copiedBlock={copiedBlock} onCopy={copyText}/>
                    )}
                    {isAiDescriptionSkeletonVisible ? (
                        <InstructionAiSummarySkeleton />
                    ) : (
                        isAiDescriptionBlockVisible && (
                            <InstructionAiSummary
                                copied={copiedBlock === 'ai_description'}
                                description={aiDescription}
                                isLoading={isAiDescriptionLoading}
                                onGenerate={generateDescriptionOnly}
                                onCopy={copyText}
                            />
                        )
                    )}
                </Suspense>
            )}

            {!isExcelMode && isLoading ? (
                <AnimatedLoader
                    action={(
                        <Button danger icon={<Square size={15}/>} onClick={cancelGeneration}>
                            Остановить
                        </Button>
                    )}
                    alt="Танцующий белый кот"
                    description={isFileUploading
                        ? 'Загружаем DOCX'
                        : isInstructionLoading
                            ? 'Создаём HTML-инструкцию'
                            : 'Создаём краткое описание'}
                    imageSrc={dancingCat}
                    placement="bottom"
                    title="Идет генерация..."
                />
            ) : null}
        </Page>
    );
};

export default InstructionPage;
