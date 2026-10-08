#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <evntrace.h>
#include <cstddef>
#include <cstdio>
#include <cstring>
#include <cwchar>

namespace {
constexpr GUID kDxgiProvider = { 0xb675ec37, 0xbdb6, 0x4648, { 0xbc, 0x92, 0xf3, 0xfd, 0xc7, 0x4d, 0x3c, 0xa2 } };

struct SessionProperties {
    EVENT_TRACE_PROPERTIES props;
    wchar_t loggerName[128];
    wchar_t logFileName[MAX_PATH];
};

bool Exists(const wchar_t* path)
{
    const auto attrs = GetFileAttributesW(path);
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

bool WriteMarker(const wchar_t* path, const char* value)
{
    HANDLE file = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return false;
    DWORD written = 0;
    const auto length = static_cast<DWORD>(std::strlen(value));
    const auto ok = WriteFile(file, value, length, &written, nullptr) && written == length;
    CloseHandle(file);
    return ok;
}

ULONG StopSession(TRACEHANDLE handle, const wchar_t* name)
{
    SessionProperties stop{};
    stop.props.Wnode.BufferSize = sizeof(stop);
    stop.props.LoggerNameOffset = static_cast<ULONG>(offsetof(SessionProperties, loggerName));
    stop.props.LogFileNameOffset = static_cast<ULONG>(offsetof(SessionProperties, logFileName));
    return ControlTraceW(handle, name, &stop.props, EVENT_TRACE_CONTROL_STOP);
}
}

int wmain(int argc, wchar_t** argv)
{
    if (argc != 6 && argc != 7) {
        fwprintf(stderr, L"usage: EtwLostEventObserver.exe <session_name> <etl_path> <ready_marker> <stop_marker> <independent:0|1> [timeout_seconds]\n");
        return 2;
    }
    if (wcslen(argv[1]) >= 128 || wcslen(argv[2]) >= MAX_PATH) return 2;
    wchar_t* end = nullptr;
    const auto independent = wcstoul(argv[5], &end, 10);
    if (end == argv[5] || *end != L'\0' || independent > 1) return 2;
    unsigned long timeoutSeconds = 90;
    if (argc == 7) {
        end = nullptr;
        timeoutSeconds = wcstoul(argv[6], &end, 10);
        if (end == argv[6] || *end != L'\0' || timeoutSeconds == 0 || timeoutSeconds > 600) return 2;
    }

    SessionProperties data{};
    data.props.Wnode.BufferSize = sizeof(data);
    data.props.Wnode.ClientContext = 2;
    data.props.Wnode.Flags = WNODE_FLAG_TRACED_GUID;
    data.props.LogFileMode = EVENT_TRACE_FILE_MODE_SEQUENTIAL |
        (independent ? EVENT_TRACE_INDEPENDENT_SESSION_MODE : 0);
    data.props.BufferSize = 128;
    data.props.MinimumBuffers = 64;
    data.props.MaximumBuffers = 512;
    data.props.FlushTimer = 1;
    data.props.LoggerNameOffset = static_cast<ULONG>(offsetof(SessionProperties, loggerName));
    data.props.LogFileNameOffset = static_cast<ULONG>(offsetof(SessionProperties, logFileName));
    wcscpy_s(data.loggerName, argv[1]);
    wcscpy_s(data.logFileName, argv[2]);

    TRACEHANDLE session = 0;
    auto status = StartTraceW(&session, data.loggerName, &data.props);
    if (status != ERROR_SUCCESS) {
        fwprintf(stderr, L"StartTraceW=%lu\n", status);
        return 10;
    }
    status = EnableTraceEx2(session, &kDxgiProvider, EVENT_CONTROL_CODE_ENABLE_PROVIDER,
                            TRACE_LEVEL_VERBOSE, 0x40, 0, 0, nullptr);
    if (status != ERROR_SUCCESS) {
        StopSession(session, data.loggerName);
        fwprintf(stderr, L"EnableTraceEx2=%lu\n", status);
        return 11;
    }
    if (!WriteMarker(argv[3], "READY\n")) {
        StopSession(session, data.loggerName);
        fwprintf(stderr, L"Ready marker write failed: %lu\n", GetLastError());
        return 12;
    }

    const ULONGLONG deadline = GetTickCount64() + static_cast<ULONGLONG>(timeoutSeconds) * 1000;
    while (!Exists(argv[4]) && GetTickCount64() < deadline) Sleep(50);
    const bool stopSeen = Exists(argv[4]);

    SessionProperties query{};
    query.props.Wnode.BufferSize = sizeof(query);
    query.props.LoggerNameOffset = static_cast<ULONG>(offsetof(SessionProperties, loggerName));
    query.props.LogFileNameOffset = static_cast<ULONG>(offsetof(SessionProperties, logFileName));
    const auto queryStatus = ControlTraceW(session, data.loggerName, &query.props, EVENT_TRACE_CONTROL_QUERY);
    const auto eventsLost = queryStatus == ERROR_SUCCESS ? query.props.EventsLost : 0;
    const auto logBuffersLost = queryStatus == ERROR_SUCCESS ? query.props.LogBuffersLost : 0;
    const auto realTimeBuffersLost = queryStatus == ERROR_SUCCESS ? query.props.RealTimeBuffersLost : 0;
    const auto buffers = queryStatus == ERROR_SUCCESS ? query.props.NumberOfBuffers : 0;
    const auto freeBuffers = queryStatus == ERROR_SUCCESS ? query.props.FreeBuffers : 0;
    const auto buffersWritten = queryStatus == ERROR_SUCCESS ? query.props.BuffersWritten : 0;
    const auto stopStatus = StopSession(session, data.loggerName);

    std::printf("{\"independent\":%s,\"start_status\":%lu,\"enable_status\":%lu,\"stop_seen\":%s,\"query_status\":%lu,\"events_lost\":%lu,\"log_buffers_lost\":%lu,\"realtime_buffers_lost\":%lu,\"buffers\":%lu,\"free_buffers\":%lu,\"buffers_written\":%lu,\"stop_status\":%lu}\n",
        independent ? "true" : "false", ERROR_SUCCESS, ERROR_SUCCESS, stopSeen ? "true" : "false",
        queryStatus, eventsLost, logBuffersLost, realTimeBuffersLost, buffers, freeBuffers,
        buffersWritten, stopStatus);
    return stopSeen && queryStatus == ERROR_SUCCESS && stopStatus == ERROR_SUCCESS ? 0 : 13;
}
