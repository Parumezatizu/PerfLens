using System.Collections;
using System.Diagnostics;
using System.Globalization;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using Microsoft.Windows.EventTracing;
using Microsoft.Windows.EventTracing.Cpu;
using Microsoft.Windows.EventTracing.Disk;
using Microsoft.Windows.EventTracing.Memory;
using Microsoft.Windows.EventTracing.Processes;

internal static class Program
{
    private const long BinWidthNs = 5_000_000;
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web)
    {
        IncludeFields = true
    };

    private static int Main(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("Usage: WprEtlExtractor <trace.etl> <output-directory> [--target-exe name] [--max-private-memory-gb n] [--min-available-ram-gb n] [--min-available-commit-gb n]");
            return 2;
        }

        var options = ExtractOptions.Parse(args);
        var tracePath = Path.GetFullPath(options.TracePath);
        var outputPath = Path.GetFullPath(options.OutputPath);
        if (!File.Exists(tracePath))
        {
            Console.Error.WriteLine($"ETL not found: {tracePath}");
            return 2;
        }
        if (Directory.Exists(outputPath) && Directory.EnumerateFileSystemEntries(outputPath).Any())
        {
            Console.Error.WriteLine("Output directory must be empty. Refusing to overwrite existing data.");
            return 2;
        }

        Directory.CreateDirectory(outputPath);
        SetBackgroundPriority();
        using var guard = new ResourceGuard(options.MaxPrivateMemoryBytes, options.MinAvailableRamBytes, options.MinAvailableCommitBytes);

        try
        {
            Extract(tracePath, outputPath, options);
            return 0;
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine($"Extraction failed: {exception.GetType().Name}: {exception.Message}");
            Console.Error.WriteLine(exception.StackTrace);
            return 1;
        }
    }

    private static void Extract(string tracePath, string outputPath, ExtractOptions options)
    {
        var sourceFile = new FileInfo(tracePath);
        var sourceLength = sourceFile.Length;
        var sourceWriteTime = sourceFile.LastWriteTimeUtc;
        var startedUtc = DateTimeOffset.UtcNow;
        var logicalProcessorCount = Environment.ProcessorCount;
        var counters = new ExtractionCounters();
        var bins = new Dictionary<long, CpuBin>();
        var previousByCpu = new Dictionary<int, RunningState>();
        var callbackGate = new object();
        string targetExe = Path.GetFileName(options.TargetExecutable);
        var targetProcessIds = new HashSet<int>();
        var threadsById = new Dictionary<int, List<ThreadInfo>>();

        using var cpuScheduleWriter = new GzipJsonlWriter(Path.Combine(outputPath, "cpu_scheduling.jsonl.gz"));
        using var readyWriter = new GzipJsonlWriter(Path.Combine(outputPath, "ready_threads.jsonl.gz"));

        Console.WriteLine($"Opening read-only ETL: {sourceFile.Name} ({sourceLength:N0} bytes)");
        Console.WriteLine($"TraceProcessing 1.12.10; process={targetExe}; CPU bins={BinWidthNs / 1_000_000}ms; background priority enabled; RAM/pagefile use is permitted within emergency limits");

        // Streaming scheduler callbacks fire during Process(), before normal pending results are
        // available. Resolve process and thread lifetimes in a separate pass so callbacks can map
        // thread IDs without silently dropping all target-process rows.
        Console.WriteLine("Pass 0/5: collecting process and thread metadata before streaming callbacks.");
        using (ITraceProcessor metadataTrace = TraceProcessor.Create(tracePath))
        {
            var processPending = metadataTrace.UseProcesses();
            var threadPending = metadataTrace.UseThreads();
            metadataTrace.Process(new Progress<TraceProcessingProgress>(progress => Console.WriteLine($"TraceProcessing metadata progress: {progress}")));
            var processes = processPending.Result.Processes.ToArray();
            var threads = threadPending.Result.Threads.ToArray();
            foreach (var process in processes)
            {
                if (string.Equals(Path.GetFileName(process.ImageName), targetExe, StringComparison.OrdinalIgnoreCase))
                {
                    targetProcessIds.Add(process.Id);
                }
            }
            foreach (var thread in threads)
            {
                if (thread.Process is null)
                {
                    continue;
                }
                var info = new ThreadInfo(
                    thread.Id,
                    thread.Process.Id,
                    thread.Process.ImageName,
                    thread.Name,
                    TimestampNanoseconds(thread.CreateTime),
                    TimestampNanoseconds(thread.ExitTime));
                if (!threadsById.TryGetValue(thread.Id, out var matches))
                {
                    matches = new List<ThreadInfo>();
                    threadsById.Add(thread.Id, matches);
                }
                matches.Add(info);
            }
            WriteProcessRows(Path.Combine(outputPath, "processes.jsonl"), processes, targetProcessIds);
            WriteThreadRows(Path.Combine(outputPath, "threads.jsonl.gz"), threads, targetProcessIds);
        }

        using (ITraceProcessor trace = TraceProcessor.Create(tracePath))
        {
            ThreadInfo? ResolveThread(int? threadId, long timestampNs)
            {
                if (threadId is null)
                {
                    return null;
                }
                if (threadId == 0)
                {
                    return new ThreadInfo(0, 0, "Idle", "Idle", null, null);
                }
                if (!threadsById.TryGetValue(threadId.Value, out var matches))
                {
                    return null;
                }
                return matches
                    .Where(item => (item.CreateNs is null || item.CreateNs <= timestampNs) && (item.ExitNs is null || timestampNs <= item.ExitNs))
                    .OrderByDescending(item => item.CreateNs ?? long.MinValue)
                    .FirstOrDefault()
                    ?? matches.OrderByDescending(item => item.CreateNs ?? long.MinValue).FirstOrDefault();
            }

            trace.UseStreaming().UseContextSwitchData(ConsumerSchedule.SecondPass, context =>
            {
                if (!context.Succeeded)
                {
                    Interlocked.Increment(ref counters.ContextSwitchParseFailures);
                    return;
                }

                lock (callbackGate)
                {
                    var contextSwitch = context.Data;
                    var processor = contextSwitch.Processor;
                    var timestampNs = ToNanoseconds(contextSwitch.Timestamp);
                    counters.ContextSwitches++;
                    counters.ObserveTime(timestampNs);

                    if (previousByCpu.TryGetValue(processor, out var previous))
                    {
                        var durationNs = timestampNs - previous.TimestampNs;
                        if (durationNs > 0 && durationNs <= 5_000_000_000L)
                        {
                            AccumulateCpuBins(bins, previous, timestampNs, durationNs, targetProcessIds.Contains(previous.ProcessId ?? -1));
                            if (previous.ProcessId is int pid && targetProcessIds.Contains(pid))
                            {
                                var switchOut = contextSwitch.SwitchOut;
                                var switchOutMatchesPrevious = switchOut.ThreadId == previous.ThreadId;
                                cpuScheduleWriter.Write(new
                                {
                                    start_rel_ns = previous.TimestampNs,
                                    stop_rel_ns = timestampNs,
                                    duration_ns = durationNs,
                                    processor,
                                    process_id = pid,
                                    process_name = previous.ProcessName,
                                    thread_id = previous.ThreadId,
                                    thread_name = previous.ThreadName,
                                    end_state = switchOutMatchesPrevious ? switchOut.ThreadState?.ToString() : null,
                                    wait_reason = switchOutMatchesPrevious ? switchOut.WaitReason?.ToString() : null,
                                    switch_out_matches_previous = switchOutMatchesPrevious,
                                    switch_in_is_known_actual = previous.SwitchInIsKnownActual,
                                    switch_in_stack = (string?)null,
                                    switch_out_stack = (string?)null
                                });
                                counters.GameRunningIntervals++;
                            }
                        }
                        else if (durationNs < 0)
                        {
                            counters.ContextSwitchTimeInversions++;
                        }
                    }

                    var switchIn = contextSwitch.SwitchIn;
                    var threadId = switchIn.ThreadId;
                    var threadInfo = switchIn.IsKnownActualValue ? ResolveThread(threadId, timestampNs) : null;
                    previousByCpu[processor] = new RunningState(
                        timestampNs,
                        threadInfo?.ProcessId,
                        threadId,
                        threadInfo?.ProcessName,
                        threadInfo?.ThreadName,
                        switchIn.IsKnownActualValue,
                        processor);
                }
            });

            trace.UseStreaming().UseReadyThreadEvents(ConsumerSchedule.SecondPass, context =>
            {
                if (!context.Succeeded)
                {
                    Interlocked.Increment(ref counters.ReadyThreadParseFailures);
                    return;
                }

                lock (callbackGate)
                {
                    var ready = context.Data;
                    counters.ReadyThreadEvents++;
                    var timestampNs = ToNanoseconds(ready.Timestamp);
                    var threadInfo = ResolveThread(ready.ReadiedThreadId, timestampNs);
                    if (threadInfo is null || !targetProcessIds.Contains(threadInfo.ProcessId))
                    {
                        return;
                    }

                    counters.TargetReadyThreadEvents++;
                    counters.ObserveTime(timestampNs);
                    readyWriter.Write(new
                    {
                        timestamp_rel_ns = timestampNs,
                        timestamp_utc = ToUtc(ready.Timestamp),
                        process_id = threadInfo.ProcessId,
                        process_name = threadInfo.ProcessName,
                        thread_id = ready.ReadiedThreadId,
                        thread_name = threadInfo.ThreadName,
                        processor = ready.Processor,
                        readying_process_id = (int?)null,
                        readying_process_name = (string?)null,
                        readying_thread_id = (int?)null,
                        readying_thread_name = (string?)null,
                        adjust_reason = ready.AdjustReason.ToString(),
                        adjust_increment = ready.AdjustIncrement,
                        direct_switch_attempt = ready.IsDirectSwitchAttempt,
                        ready_stack = (string?)null
                    });
                }
            });

            Console.WriteLine("Pass 1/5: streaming CPU scheduling and ready-thread events.");
            trace.Process(new Progress<TraceProcessingProgress>(progress =>
            {
                Console.WriteLine($"TraceProcessing pass 1 progress: {progress}");
            }));

        }

        ExtractCpuSamples(tracePath, outputPath, targetProcessIds, counters);
        ExtractDiskAndHardFaults(tracePath, outputPath, targetProcessIds, counters);
        ExtractInterruptsAndMemory(tracePath, outputPath, counters);

        WriteCpuBins(Path.Combine(outputPath, "system_cpu_bins.jsonl.gz"), bins, counters, logicalProcessorCount);

        sourceFile.Refresh();
        var sourceUnchanged = sourceFile.Length == sourceLength && sourceFile.LastWriteTimeUtc == sourceWriteTime;
        var metadata = new
        {
            schema_version = 1,
            source_file_name = Path.GetFileName(tracePath),
            source_file_size_bytes = sourceLength,
            source_last_write_utc = sourceWriteTime.ToString("O", CultureInfo.InvariantCulture),
            source_unchanged_during_extraction = sourceUnchanged,
            host_name = Environment.MachineName,
            os_version = Environment.OSVersion.VersionString,
            extractor = "WprEtlExtractor",
            trace_processing_package = "Microsoft.Windows.EventTracing.Processing.All",
            trace_processing_version = "1.12.10",
            target_executable = targetExe,
            target_process_ids = targetProcessIds.OrderBy(id => id).ToArray(),
            target_process_found = targetProcessIds.Count > 0,
            logical_processor_count = logicalProcessorCount,
            timeline_bin_width_ns = BinWidthNs,
            start_time_utc = startedUtc.ToString("O", CultureInfo.InvariantCulture),
            end_time_utc = DateTimeOffset.UtcNow.ToString("O", CultureInfo.InvariantCulture),
            first_event_rel_ns = counters.FirstEventNs,
            last_event_rel_ns = counters.LastEventNs,
            counters,
            notes = new[]
            {
                "CPU scheduling callbacks are streamed; target running intervals and 5 ms system bins are derived from context switches.",
                "ETL was opened for reading only. Source size and last-write time are compared before and after extraction.",
                "Context-switch callbacks expose thread IDs without per-switch stacks in this package; sampled CPU, thread-create, and disk initialization stacks are exported when available.",
                "Symbol loading is disabled to avoid network access and symbol-cache writes."
            }
        };
        File.WriteAllText(Path.Combine(outputPath, "metadata.json"), JsonSerializer.Serialize(metadata, JsonOptions), new UTF8Encoding(false));

        if (!sourceUnchanged)
        {
            throw new InvalidOperationException("The ETL size or last-write time changed during extraction; output must be treated as invalid.");
        }

        Console.WriteLine($"Extracted process IDs: {(targetProcessIds.Count == 0 ? "none" : string.Join(",", targetProcessIds.OrderBy(id => id)))}");
        Console.WriteLine($"Context switches={counters.ContextSwitches:N0}; game CPU intervals={counters.GameRunningIntervals:N0}; samples={counters.TargetCpuSamples:N0}; disk rows={counters.RelevantDiskActivities:N0}; hard faults={counters.HardFaults:N0}; DPC/ISR rows={counters.InterruptActivities:N0}; memory snapshots={counters.MemorySnapshots:N0}");
        Console.WriteLine($"Source unchanged={sourceUnchanged}; raw export={outputPath}");
    }

    private static void ExtractCpuSamples(string tracePath, string outputPath, HashSet<int> targetProcessIds, ExtractionCounters counters)
    {
        using ITraceProcessor trace = TraceProcessor.Create(tracePath);
        var processPending = trace.UseProcesses();
        var threadPending = trace.UseThreads();
        var samplePending = trace.UseCpuSamplingData();
        Console.WriteLine("Pass 2/5: collecting sampled CPU stacks.");
        trace.Process(new Progress<TraceProcessingProgress>(progress => Console.WriteLine($"TraceProcessing pass 2/5 progress: {progress}")));
        _ = processPending.Result;
        _ = threadPending.Result;
        WriteCpuSamples(Path.Combine(outputPath, "cpu_samples.jsonl.gz"), samplePending.Result.Samples, targetProcessIds, counters);
    }

    private static void ExtractDiskAndHardFaults(string tracePath, string outputPath, HashSet<int> targetProcessIds, ExtractionCounters counters)
    {
        using ITraceProcessor trace = TraceProcessor.Create(tracePath);
        var processPending = trace.UseProcesses();
        var threadPending = trace.UseThreads();
        var diskPending = trace.UseDiskIOData();
        var hardFaultPending = trace.UseHardFaults();
        Console.WriteLine("Pass 3/5: collecting disk I/O and hard faults.");
        trace.Process(new Progress<TraceProcessingProgress>(progress => Console.WriteLine($"TraceProcessing pass 3/5 progress: {progress}")));
        _ = processPending.Result;
        _ = threadPending.Result;
        WriteDiskActivities(Path.Combine(outputPath, "disk_io.jsonl.gz"), diskPending.Result.Activity, targetProcessIds, counters);
        WriteHardFaults(Path.Combine(outputPath, "hard_faults.jsonl.gz"), hardFaultPending.Result.Faults, counters);
    }

    private static void ExtractInterruptsAndMemory(string tracePath, string outputPath, ExtractionCounters counters)
    {
        using ITraceProcessor trace = TraceProcessor.Create(tracePath);
        var interruptPending = trace.UseInterruptHandlingData();
        var memoryPending = trace.UseMemoryUtilizationData();
        Console.WriteLine("Pass 4/5: collecting DPC/ISR and memory utilization.");
        trace.Process(new Progress<TraceProcessingProgress>(progress => Console.WriteLine($"TraceProcessing pass 4/5 progress: {progress}")));
        WriteInterruptRows(Path.Combine(outputPath, "dpc_isr.jsonl.gz"), interruptPending.Result, counters);
        WriteMemoryRows(Path.Combine(outputPath, "memory_utilization.jsonl.gz"), memoryPending.Result, counters);
    }

    private static void WriteProcessRows(string path, IEnumerable<IProcess> processes, HashSet<int> targetPids)
    {
        using var writer = new JsonlWriter(path);
        foreach (var process in processes.Where(p => targetPids.Contains(p.Id)))
        {
            writer.Write(new
            {
                process_id = process.Id,
                process_name = process.ImageName,
                create_time = TimestampObject(process.CreateTime),
                exit_time = TimestampObject(process.ExitTime),
                command_line = process.CommandLine
            });
        }
    }

    private static void WriteThreadRows(string path, IEnumerable<IThread> threads, HashSet<int> targetPids)
    {
        using var writer = new GzipJsonlWriter(path);
        foreach (var thread in threads)
        {
            var process = thread.Process;
            if (process is null || !targetPids.Contains(process.Id))
            {
                continue;
            }
            writer.Write(new
            {
                process_id = process.Id,
                process_name = process.ImageName,
                thread_id = thread.Id,
                thread_name = thread.Name,
                create_time = TimestampObject(thread.CreateTime),
                exit_time = TimestampObject(thread.ExitTime),
                base_priority = thread.BasePriority,
                start_address = thread.StartAddress.ToString(),
                new_thread_stack = StackText(thread.CreateStack),
                exit_stack = StackText(thread.ExitStack)
            });
        }
    }

    private static void WriteCpuSamples(string path, IEnumerable<ICpuSample> samples, HashSet<int> targetPids, ExtractionCounters counters)
    {
        using var writer = new GzipJsonlWriter(path);
        foreach (var sample in samples)
        {
            var process = sample.Process;
            if (process is null || !targetPids.Contains(process.Id))
            {
                continue;
            }
            var thread = sample.Thread;
            writer.Write(new
            {
                timestamp_rel_ns = ToNanoseconds(sample.Timestamp),
                timestamp_utc = ToUtc(sample.Timestamp),
                weight_ns = ToNanoseconds(sample.Weight),
                processor = sample.Processor,
                process_id = process.Id,
                process_name = process.ImageName,
                thread_id = thread?.Id,
                thread_name = thread?.Name,
                instruction_pointer = sample.InstructionPointer.ToString(),
                image = ImageName(sample.Image),
                top_stack_frame = ObjectText(sample.TopStackFrame),
                call_stack = StackText(sample.Stack),
                is_dpc = sample.IsExecutingDeferredProcedureCall,
                is_isr = sample.IsExecutingInterruptServicingRoutine
            });
            counters.TargetCpuSamples++;
        }
    }

    private static void WriteDiskActivities(string path, IEnumerable<IDiskActivity> activities, HashSet<int> targetPids, ExtractionCounters counters)
    {
        using var writer = new GzipJsonlWriter(path);
        foreach (var io in activities)
        {
            var process = io.IssuingProcess;
            var thread = io.IssuingThread;
            var fullPath = io.Path ?? io.FileName ?? string.Empty;
            var relevantPath = IsRelevantStoragePath(fullPath);
            if ((process is null || !targetPids.Contains(process.Id)) && !relevantPath)
            {
                continue;
            }

            writer.Write(new
            {
                initialize_rel_ns = ToNanoseconds(io.InitializeTime),
                complete_rel_ns = ToNanoseconds(io.CompleteTime),
                initialize_utc = ToUtc(io.InitializeTime),
                complete_utc = ToUtc(io.CompleteTime),
                io_time_ns = ToNanoseconds(io.IODuration),
                service_time_ns = ToNanoseconds(io.DiskServiceDuration),
                process_id = process?.Id,
                process_name = process?.ImageName,
                thread_id = thread?.Id,
                thread_name = thread?.Name,
                io_type = io.IOType.ToString(),
                path = fullPath,
                file_name = io.FileName,
                size_bytes = io.Size.Bytes,
                disk_number = io.Disk,
                queue_depth_at_start = io.QueueDepthAtInitializeTime,
                queue_depth_at_complete = io.QueueDepthAtCompleteTime,
                byte_offset = io.ByteOffset,
                source = io.Source.ToString(),
                priority = io.Priority.ToString(),
                initialize_stack = StackText(io.InitializeStack),
            });
            counters.RelevantDiskActivities++;
        }
    }

    private static void WriteHardFaults(string path, IEnumerable<IHardFault> faults, ExtractionCounters counters)
    {
        using var writer = new GzipJsonlWriter(path);
        foreach (var fault in faults)
        {
            var process = fault.FaultingProcess;
            var thread = fault.FaultingThread;
            writer.Write(new
            {
                timestamp_rel_ns = ToNanoseconds(fault.Timestamp),
                timestamp_utc = ToUtc(fault.Timestamp),
                process_id = process?.Id,
                process_name = process?.ImageName,
                thread_id = thread?.Id,
                thread_name = thread?.Name,
                path = fault.Path,
                file_name = fault.FileName,
                size_bytes = fault.Size.Bytes,
                io_time_ns = ToNanoseconds(fault.IODuration),
                file_offset = fault.FileOffset,
                symbol = ObjectText(fault.Symbol)
            });
            counters.HardFaults++;
            if (process?.ImageName.Equals("Client-Win64-Shipping.exe", StringComparison.OrdinalIgnoreCase) == true)
            {
                counters.TargetHardFaults++;
            }
        }
    }

    private static void WriteInterruptRows(string path, object source, ExtractionCounters counters)
    {
        using var writer = new GzipJsonlWriter(path);
        var records = FindEnumerable(source, "Activities", "Activity", "Intervals", "Fragments").ToArray();
        foreach (var item in records)
        {
            var interval = GetProperty(item, "Interval") ?? item;
            var fragments = FindEnumerable(item, "Fragments").ToArray();
            var start = GetProperty(interval, "StartTime");
            var stop = GetProperty(interval, "StopTime");
            var duration = GetProperty(item, "Duration") ?? GetProperty(interval, "Duration");
            var module = GetProperty(interval, "HandlerImage") ?? GetProperty(item, "HandlerImage");
            writer.Write(new
            {
                start_rel_ns = TimestampNanoseconds(start),
                stop_rel_ns = TimestampNanoseconds(stop),
                start_utc = TimestampUtc(start),
                stop_utc = TimestampUtc(stop),
                duration_ns = DurationNanoseconds(duration) ?? DifferenceNanoseconds(start, stop),
                processor = Scalar(GetProperty(interval, "Processor") ?? GetProperty(item, "Processor")),
                kind = Scalar(GetProperty(interval, "Type") ?? GetProperty(item, "Type")),
                module = ImageName(module) ?? ObjectText(module),
                routine_address = ObjectText(GetProperty(interval, "HandlerRoutineAddress")),
                stack_frame = ObjectText(GetProperty(interval, "HandlerStackFrame")),
                fragment_count = fragments.Length,
                fragments = fragments.Select(FragmentRecord).ToArray()
            });
            counters.InterruptActivities++;
        }
        counters.InterruptSourceShape = PropertyNames(source);
        counters.InterruptRecordType = records.FirstOrDefault()?.GetType().FullName;
    }

    private static object FragmentRecord(object fragment)
    {
        return new
        {
            start_rel_ns = TimestampNanoseconds(GetProperty(fragment, "StartTime")),
            stop_rel_ns = TimestampNanoseconds(GetProperty(fragment, "StopTime")),
            start_utc = TimestampUtc(GetProperty(fragment, "StartTime")),
            stop_utc = TimestampUtc(GetProperty(fragment, "StopTime")),
            duration_ns = DurationNanoseconds(GetProperty(fragment, "Duration")),
            processor = Scalar(GetProperty(fragment, "Processor")),
            kind = Scalar(GetProperty(fragment, "Type")),
            module = ImageName(GetProperty(fragment, "HandlerImage"))
        };
    }

    private static void WriteMemoryRows(string path, object source, ExtractionCounters counters)
    {
        using var writer = new GzipJsonlWriter(path);
        var records = FindEnumerable(source, "Snapshots", "Snapshot", "UtilizationSnapshots").ToArray();
        foreach (var snapshot in records)
        {
            writer.Write(new
            {
                timestamp_rel_ns = TimestampNanoseconds(GetProperty(snapshot, "Timestamp")),
                timestamp_utc = TimestampUtc(GetProperty(snapshot, "Timestamp")),
                commit_bytes = SizeBytes(GetProperty(snapshot, "CommitSize")),
                active_in_use_bytes = SizeBytes(GetProperty(snapshot, "InUseListSize")),
                standby_bytes = SizeBytes(GetProperty(snapshot, "StandbyListSize")),
                modified_bytes = SizeBytes(GetProperty(snapshot, "ModifiedListSize")),
                free_bytes = SizeBytes(GetProperty(snapshot, "FreeListSize")),
                zero_bytes = SizeBytes(GetProperty(snapshot, "ZeroListSize")),
                modified_pagefile_bytes = SizeBytes(GetProperty(snapshot, "ModifiedPageFileDataSize")),
                snapshot_type = snapshot.GetType().FullName
            });
            counters.MemorySnapshots++;
        }
        counters.MemorySourceShape = PropertyNames(source);
        counters.MemoryRecordType = records.FirstOrDefault()?.GetType().FullName;
    }

    private static void WriteCpuBins(string path, Dictionary<long, CpuBin> bins, ExtractionCounters counters, int logicalProcessorCount)
    {
        using var writer = new GzipJsonlWriter(path);
        if (bins.Count == 0)
        {
            return;
        }

        var first = bins.Keys.Min();
        var last = bins.Keys.Max();
        for (var start = first; start <= last; start += BinWidthNs)
        {
            bins.TryGetValue(start, out var bin);
            writer.Write(new
            {
                start_rel_ns = start,
                stop_rel_ns = start + BinWidthNs,
                bin_width_ns = BinWidthNs,
                logical_processor_count = logicalProcessorCount,
                cpu_coverage_ns = bin?.CoverageNs ?? 0,
                cpu_running_ns = bin?.RunningNs ?? 0,
                cpu_idle_ns = bin?.IdleNs ?? 0,
                game_running_ns = bin?.GameRunningNs ?? 0
            });
            counters.CpuBins++;
        }
    }

    private static void AccumulateCpuBins(Dictionary<long, CpuBin> bins, RunningState running, long stopNs, long durationNs, bool isGame)
    {
        var cursor = running.TimestampNs;
        while (cursor < stopNs)
        {
            var binStart = cursor / BinWidthNs * BinWidthNs;
            var pieceEnd = Math.Min(stopNs, binStart + BinWidthNs);
            var piece = pieceEnd - cursor;
            if (!bins.TryGetValue(binStart, out var bin))
            {
                bin = new CpuBin();
                bins.Add(binStart, bin);
            }
            bin.CoverageNs += piece;
            bin.RunningNs += piece;
            if (isGame)
            {
                bin.GameRunningNs += piece;
            }
            if (running.ProcessId == 0 || string.Equals(running.ProcessName, "Idle", StringComparison.OrdinalIgnoreCase))
            {
                bin.IdleNs += piece;
            }
            cursor = pieceEnd;
        }
    }

    private static bool IsRelevantStoragePath(string path)
    {
        return path.Contains("pagefile.sys", StringComparison.OrdinalIgnoreCase)
            || path.Contains("wuthering", StringComparison.OrdinalIgnoreCase)
            || path.Contains("wuthering waves", StringComparison.OrdinalIgnoreCase)
            || path.Contains("client-win64-shipping", StringComparison.OrdinalIgnoreCase)
            || path.Contains("wuwa", StringComparison.OrdinalIgnoreCase);
    }

    private static string? StackText(object? stack)
    {
        if (stack is null)
        {
            return null;
        }

        var frameCollection = GetProperty(stack, "Frames") ?? GetProperty(stack, "StackFrames") ?? GetProperty(stack, "FrameCollection");
        if (frameCollection is IEnumerable frames && frameCollection is not string)
        {
            var names = new List<string>();
            foreach (var frame in frames)
            {
                if (frame is null)
                {
                    continue;
                }
                var description = FrameText(frame);
                if (!string.IsNullOrWhiteSpace(description))
                {
                    names.Add(description);
                }
                if (names.Count >= 96)
                {
                    names.Add("…");
                    break;
                }
            }
            if (names.Count > 0)
            {
                return string.Join(" <- ", names);
            }
        }

        if (stack is IEnumerable sequence && stack is not string)
        {
            var items = sequence.Cast<object?>().Where(x => x is not null).Take(96).Select(x => FrameText(x!)).Where(x => !string.IsNullOrWhiteSpace(x)).ToArray();
            if (items.Length > 0)
            {
                return string.Join(" <- ", items);
            }
        }

        var text = stack.ToString();
        return string.IsNullOrWhiteSpace(text) || text == stack.GetType().FullName ? null : text;
    }

    private static string? FrameText(object frame)
    {
        var symbol = GetProperty(frame, "Symbol");
        var image = GetProperty(frame, "Image");
        var text = ObjectText(symbol) ?? ObjectText(GetProperty(frame, "Name"));
        var module = ImageName(image);
        var address = ObjectText(GetProperty(frame, "Address")) ?? ObjectText(GetProperty(frame, "InstructionPointer"));
        if (!string.IsNullOrWhiteSpace(text))
        {
            return string.IsNullOrWhiteSpace(module) || text.Contains(module, StringComparison.OrdinalIgnoreCase) ? text : $"{module}!{text}";
        }
        if (!string.IsNullOrWhiteSpace(module))
        {
            return string.IsNullOrWhiteSpace(address) ? module : $"{module}+{address}";
        }
        var fallback = frame.ToString();
        return fallback == frame.GetType().FullName ? null : fallback;
    }

    private static object? TimestampObject(TraceTimestamp? timestamp)
    {
        if (timestamp is not { HasValue: true } value)
        {
            return null;
        }
        return new { timestamp_rel_ns = ToNanoseconds(value), timestamp_utc = ToUtc(value) };
    }

    private static long ToNanoseconds(TraceTimestamp timestamp) => (long)Math.Round(timestamp.TotalSeconds * 1_000_000_000m, MidpointRounding.AwayFromZero);
    private static long ToNanoseconds(TraceDuration duration) => (long)Math.Round(duration.TotalSeconds * 1_000_000_000m, MidpointRounding.AwayFromZero);
    private static long ToNanoseconds(TimeSpan duration) => (long)Math.Round(duration.TotalSeconds * 1_000_000_000d, MidpointRounding.AwayFromZero);
    private static string ToUtc(TraceTimestamp timestamp) => timestamp.DateTimeOffset.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture);

    private static long? TimestampNanoseconds(object? value)
    {
        if (value is TraceTimestamp timestamp && timestamp.HasValue)
        {
            return ToNanoseconds(timestamp);
        }
        return null;
    }

    private static string? TimestampUtc(object? value)
    {
        if (value is TraceTimestamp timestamp && timestamp.HasValue)
        {
            return ToUtc(timestamp);
        }
        return null;
    }

    private static long? DurationNanoseconds(object? value)
    {
        if (value is TraceDuration duration && duration.HasValue)
        {
            return ToNanoseconds(duration);
        }
        return null;
    }

    private static long? DifferenceNanoseconds(object? start, object? stop)
    {
        var startNs = TimestampNanoseconds(start);
        var stopNs = TimestampNanoseconds(stop);
        return startNs is not null && stopNs is not null ? stopNs - startNs : null;
    }

    private static long? SizeBytes(object? value)
    {
        if (value is null)
        {
            return null;
        }
        if (value is DataSize size)
        {
            return size.Bytes;
        }
        var bytes = GetProperty(value, "Bytes");
        return bytes is null ? null : Convert.ToInt64(bytes, CultureInfo.InvariantCulture);
    }

    private static string? ImageName(object? image)
    {
        if (image is null)
        {
            return null;
        }
        return ObjectText(GetProperty(image, "Name"))
            ?? ObjectText(GetProperty(image, "FileName"))
            ?? ObjectText(image);
    }

    private static object? Scalar(object? value)
    {
        return value switch
        {
            null => null,
            string text => text,
            Enum enumValue => enumValue.ToString(),
            DateTimeOffset dto => dto.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture),
            DateTime dt => dt.ToUniversalTime().ToString("O", CultureInfo.InvariantCulture),
            TraceTimestamp timestamp when timestamp.HasValue => TimestampObject(timestamp),
            TraceDuration duration when duration.HasValue => ToNanoseconds(duration),
            DataSize size => size.Bytes,
            IProcess process => new { process_id = process.Id, process_name = process.ImageName },
            IThread thread => new { thread_id = thread.Id, thread_name = thread.Name, process_id = thread.Process?.Id, process_name = thread.Process?.ImageName },
            _ when value.GetType().IsPrimitive || value.GetType() == typeof(decimal) => value,
            _ => ObjectText(value)
        };
    }

    private static string? ObjectText(object? value)
    {
        if (value is null)
        {
            return null;
        }
        if (value is string text)
        {
            return text;
        }
        if (value is Enum enumValue)
        {
            return enumValue.ToString();
        }
        if (value is IProcess process)
        {
            return process.ImageName;
        }
        if (value is IThread thread)
        {
            return thread.Name;
        }
        var name = GetProperty(value, "Name") ?? GetProperty(value, "FormattedName") ?? GetProperty(value, "SymbolName");
        if (name is string nameText && !string.IsNullOrWhiteSpace(nameText))
        {
            return nameText;
        }
        var formatted = value.ToString();
        return string.IsNullOrWhiteSpace(formatted) || formatted == value.GetType().FullName ? null : formatted;
    }

    private static object? GetProperty(object? instance, string name)
    {
        if (instance is null)
        {
            return null;
        }
        try
        {
            return instance.GetType().GetProperty(name, BindingFlags.Instance | BindingFlags.Public)?.GetValue(instance);
        }
        catch
        {
            return null;
        }
    }

    private static IEnumerable<object> FindEnumerable(object source, params string[] propertyNames)
    {
        foreach (var propertyName in propertyNames)
        {
            var value = GetProperty(source, propertyName);
            if (value is IEnumerable items && value is not string)
            {
                foreach (var item in items)
                {
                    if (item is not null)
                    {
                        yield return item;
                    }
                }
                yield break;
            }
        }
    }

    private static string[] PropertyNames(object source)
    {
        return source.GetType().GetProperties(BindingFlags.Instance | BindingFlags.Public).Select(property => property.Name).OrderBy(name => name, StringComparer.Ordinal).ToArray();
    }

    private static void SetBackgroundPriority()
    {
        try
        {
            using var process = Process.GetCurrentProcess();
            process.PriorityClass = ProcessPriorityClass.BelowNormal;
            _ = SetPriorityClass(GetCurrentProcess(), 0x00100000); // PROCESS_MODE_BACKGROUND_BEGIN also lowers I/O priority.
        }
        catch (Exception exception)
        {
            Console.Error.WriteLine($"Could not set background priority: {exception.Message}");
        }
    }

    private static bool SetPriorityClass(IntPtr process, uint priorityClass) => NativeSetPriorityClass(process, priorityClass);

    [DllImport("kernel32.dll", EntryPoint = "GetCurrentProcess")]
    private static extern IntPtr GetCurrentProcess();

    [DllImport("kernel32.dll", EntryPoint = "SetPriorityClass", SetLastError = true)]
    private static extern bool NativeSetPriorityClass(IntPtr process, uint priorityClass);

    private sealed record RunningState(long TimestampNs, int? ProcessId, int? ThreadId, string? ProcessName, string? ThreadName, bool SwitchInIsKnownActual, int Processor);
    private sealed record ThreadInfo(int ThreadId, int ProcessId, string? ProcessName, string? ThreadName, long? CreateNs, long? ExitNs);

    private sealed class CpuBin
    {
        public long CoverageNs;
        public long RunningNs;
        public long IdleNs;
        public long GameRunningNs;
    }

    private sealed class ExtractionCounters
    {
        public long ContextSwitches;
        public long ContextSwitchParseFailures;
        public long ContextSwitchTimeInversions;
        public long GameRunningIntervals;
        public long ReadyThreadEvents;
        public long ReadyThreadParseFailures;
        public long TargetReadyThreadEvents;
        public long TargetCpuSamples;
        public long RelevantDiskActivities;
        public long HardFaults;
        public long TargetHardFaults;
        public long InterruptActivities;
        public long MemorySnapshots;
        public long CpuBins;
        public string[]? InterruptSourceShape;
        public string? InterruptRecordType;
        public string[]? MemorySourceShape;
        public string? MemoryRecordType;
        public long FirstEventNs = long.MaxValue;
        public long LastEventNs = long.MinValue;

        public void ObserveTime(long timestampNs)
        {
            if (timestampNs < FirstEventNs)
            {
                FirstEventNs = timestampNs;
            }
            if (timestampNs > LastEventNs)
            {
                LastEventNs = timestampNs;
            }
        }
    }

    private sealed class ExtractOptions(string tracePath, string outputPath, string targetExecutable, long maxPrivateMemoryBytes, long minAvailableRamBytes, long minAvailableCommitBytes)
    {
        public string TracePath { get; } = tracePath;
        public string OutputPath { get; } = outputPath;
        public string TargetExecutable { get; } = targetExecutable;
        public long MaxPrivateMemoryBytes { get; } = maxPrivateMemoryBytes;
        public long MinAvailableRamBytes { get; } = minAvailableRamBytes;
        public long MinAvailableCommitBytes { get; } = minAvailableCommitBytes;

        public static ExtractOptions Parse(string[] args)
        {
            var target = "Client-Win64-Shipping.exe";
            var maxPrivateGb = 22d;
            var minAvailableGb = 2d;
            var minAvailableCommitGb = 4d;
            for (var index = 2; index < args.Length; index++)
            {
                var option = args[index];
                if (index + 1 >= args.Length)
                {
                    throw new ArgumentException($"Missing value for {option}");
                }
                var value = args[++index];
                switch (option)
                {
                    case "--target-exe": target = value; break;
                    case "--max-private-memory-gb": maxPrivateGb = double.Parse(value, CultureInfo.InvariantCulture); break;
                    case "--min-available-ram-gb": minAvailableGb = double.Parse(value, CultureInfo.InvariantCulture); break;
                    case "--min-available-commit-gb": minAvailableCommitGb = double.Parse(value, CultureInfo.InvariantCulture); break;
                    default: throw new ArgumentException($"Unknown option: {option}");
                }
            }
            if (maxPrivateGb < 1 || minAvailableGb < 1 || minAvailableCommitGb < 1)
            {
                throw new ArgumentOutOfRangeException("Memory limits must be at least 1 GiB.");
            }
            return new ExtractOptions(
                args[0], args[1], target,
                (long)(maxPrivateGb * 1024 * 1024 * 1024),
                (long)(minAvailableGb * 1024 * 1024 * 1024),
                (long)(minAvailableCommitGb * 1024 * 1024 * 1024));
        }
    }

    private sealed class ResourceGuard : IDisposable
    {
        private readonly long _maxPrivateBytes;
        private readonly long _minAvailableBytes;
        private readonly long _minAvailableCommitBytes;
        private readonly Timer _timer;
        private readonly Stopwatch _stopwatch = Stopwatch.StartNew();
        private int _guardFailure;

        public ResourceGuard(long maxPrivateBytes, long minAvailableBytes, long minAvailableCommitBytes)
        {
            _maxPrivateBytes = maxPrivateBytes;
            _minAvailableBytes = minAvailableBytes;
            _minAvailableCommitBytes = minAvailableCommitBytes;
            _timer = new Timer(Check, null, TimeSpan.FromMilliseconds(500), TimeSpan.FromSeconds(1));
        }

        private void Check(object? _)
        {
            if (Volatile.Read(ref _guardFailure) != 0)
            {
                return;
            }
            try
            {
                using var process = Process.GetCurrentProcess();
                var privateBytes = process.PrivateMemorySize64;
                var availableBytes = AvailablePhysicalBytes();
                var availableCommitBytes = AvailableCommitBytes();
                if (_stopwatch.Elapsed.TotalSeconds >= 10)
                {
                    Console.Error.WriteLine($"Resource monitor: elapsed={_stopwatch.Elapsed:hh\\:mm\\:ss}; private={privateBytes / 1024d / 1024 / 1024:F1}GiB; available RAM={availableBytes / 1024d / 1024 / 1024:F1}GiB; available commit/pagefile={availableCommitBytes / 1024d / 1024 / 1024:F1}GiB");
                }
                if (privateBytes > _maxPrivateBytes || availableBytes < _minAvailableBytes || availableCommitBytes < _minAvailableCommitBytes)
                {
                    if (Interlocked.Exchange(ref _guardFailure, 1) == 0)
                    {
                        Console.Error.WriteLine($"Safety stop: private memory={privateBytes / 1024d / 1024 / 1024:F1}GiB (limit {_maxPrivateBytes / 1024d / 1024 / 1024:F1}GiB), available RAM={availableBytes / 1024d / 1024 / 1024:F1}GiB (minimum {_minAvailableBytes / 1024d / 1024 / 1024:F1}GiB), available commit/pagefile={availableCommitBytes / 1024d / 1024 / 1024:F1}GiB (minimum {_minAvailableCommitBytes / 1024d / 1024 / 1024:F1}GiB). Partial export will be removed by the launcher.");
                        Environment.Exit(42);
                    }
                }
            }
            catch (Exception exception)
            {
                if (Interlocked.Exchange(ref _guardFailure, 1) == 0)
                {
                    Console.Error.WriteLine($"Safety stop: resource monitor failed ({exception.GetType().Name}: {exception.Message}). Partial export will be removed by the launcher.");
                    Environment.Exit(43);
                }
            }
        }

        public void Dispose()
        {
            _timer.Dispose();
            _ = NativeSetPriorityClass(GetCurrentProcess(), 0x00200000); // PROCESS_MODE_BACKGROUND_END
        }

        private static long AvailablePhysicalBytes()
        {
            var status = new MemoryStatusEx { Length = (uint)Marshal.SizeOf<MemoryStatusEx>() };
            return GlobalMemoryStatusEx(ref status) ? (long)status.AvailablePhysical : 0;
        }

        private static long AvailableCommitBytes()
        {
            var status = new MemoryStatusEx { Length = (uint)Marshal.SizeOf<MemoryStatusEx>() };
            return GlobalMemoryStatusEx(ref status) ? (long)status.AvailablePageFile : 0;
        }
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Auto)]
    private struct MemoryStatusEx
    {
        public uint Length;
        public uint MemoryLoad;
        public ulong TotalPhysical;
        public ulong AvailablePhysical;
        public ulong TotalPageFile;
        public ulong AvailablePageFile;
        public ulong TotalVirtual;
        public ulong AvailableVirtual;
        public ulong AvailableExtendedVirtual;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GlobalMemoryStatusEx(ref MemoryStatusEx buffer);

    private sealed class JsonlWriter : IDisposable
    {
        private readonly StreamWriter _writer;

        public JsonlWriter(string path)
        {
            _writer = new StreamWriter(new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.Read), new UTF8Encoding(false), 1 << 16);
        }

        public void Write<T>(T value) => _writer.WriteLine(JsonSerializer.Serialize(value, JsonOptions));
        public void Dispose() => _writer.Dispose();
    }

    private sealed class GzipJsonlWriter : IDisposable
    {
        private readonly StreamWriter _writer;

        public GzipJsonlWriter(string path)
        {
            var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.Read, 1 << 16, FileOptions.SequentialScan);
            var gzip = new GZipStream(stream, CompressionLevel.Fastest, leaveOpen: false);
            _writer = new StreamWriter(gzip, new UTF8Encoding(false), 1 << 16);
        }

        public void Write<T>(T value) => _writer.WriteLine(JsonSerializer.Serialize(value, JsonOptions));
        public void Dispose() => _writer.Dispose();
    }
}
