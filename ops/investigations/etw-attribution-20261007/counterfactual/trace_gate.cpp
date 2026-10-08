#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <evntrace.h>
#include <pdh.h>
#include <pdhmsg.h>
#include <objbase.h>
#include <cstdio>
#include <cwchar>
#include <cwctype>
#include <cerrno>
#include <vector>
#include <string>
#include <limits>

static constexpr wchar_t kHistorical[] = L"20261005T150227Z_dwm.exe_b41992e7";
static constexpr wchar_t kOwnPrefix[] = L"PerfLensCounterfactualSelfTest_";
static const GUID kHistoricalGuid = {0x3c24b945, 0xc03e, 0x11f1, {0x91, 0x6d, 0xc8, 0xa3, 0xe8, 0x7f, 0xc7, 0xb0}};
static constexpr ULONG64 kHistoricalHandle = 41;
static constexpr ULONG kHistoricalMode = 8388864;
struct Query {
    std::vector<unsigned char> bytes;
    Query() : bytes(sizeof(EVENT_TRACE_PROPERTIES) + 2 * 32768 * sizeof(wchar_t)) {
        auto p = props();
        p->Wnode.BufferSize = static_cast<ULONG>(bytes.size());
        p->LoggerNameOffset = sizeof(EVENT_TRACE_PROPERTIES);
        p->LogFileNameOffset = sizeof(EVENT_TRACE_PROPERTIES) + 32768 * sizeof(wchar_t);
    }
    EVENT_TRACE_PROPERTIES* props() { return reinterpret_cast<EVENT_TRACE_PROPERTIES*>(bytes.data()); }
};
static bool allowed_query(const std::wstring& name) {
    if (name == kHistorical) return true;
    std::wstring prefix = kOwnPrefix;
    if (name.size() != prefix.size() + 32 || name.compare(0, prefix.size(), prefix)) return false;
    for (auto c : name.substr(prefix.size())) if (!((c >= L'0' && c <= L'9') || (c >= L'a' && c <= L'f'))) return false;
    return true;
}
static bool allowed_stop(const std::wstring& name) {
    return name == kHistorical;
}
static std::wstring guid_text(const GUID& g) {
    wchar_t text[40]{};
    if (!StringFromGUID2(g, text, 40)) return L"";
    return text;
}
static bool guid_equal(const GUID& a, const GUID& b) { return IsEqualGUID(a, b) != 0; }
static bool strict_guid_arg(const wchar_t* text) {
    if (!text || wcslen(text) != 38 || text[0] != L'{' || text[37] != L'}') return false;
    for (int i = 1; i < 37; ++i) {
        if (i == 9 || i == 14 || i == 19 || i == 24) { if (text[i] != L'-') return false; }
        else if (!((text[i] >= L'0' && text[i] <= L'9') || (text[i] >= L'a' && text[i] <= L'f') || (text[i] >= L'A' && text[i] <= L'F'))) return false;
    }
    return true;
}
static bool handle_arg(const wchar_t* text, ULONG64& value) {
    if (!text || !*text) return false;
    for (const wchar_t* p = text; *p; ++p) if (*p < L'0' || *p > L'9') return false;
    errno = 0; wchar_t* end = nullptr;
    value = _wcstoui64(text, &end, 10);
    return errno != ERANGE && end && !*end && value != 0;
}
static bool mode_arg(const wchar_t* text, ULONG& value) {
    if (!text || !*text) return false;
    for (const wchar_t* p = text; *p; ++p) if (*p < L'0' || *p > L'9') return false;
    errno = 0; wchar_t* end = nullptr;
    const auto parsed = wcstoul(text, &end, 10);
    if (errno == ERANGE || !end || *end || parsed > std::numeric_limits<ULONG>::max()) return false;
    value = static_cast<ULONG>(parsed);
    return true;
}
static bool consumers(const std::wstring& name, LONGLONG& value) {
    PDH_HQUERY query{}; PDH_HCOUNTER counter{};
    if (PdhOpenQueryW(nullptr, 0, &query) != ERROR_SUCCESS) return false;
    std::wstring path = L"\\Event Tracing for Windows Session(" + name + L")\\Number of Real-Time Consumers";
    auto status = PdhAddEnglishCounterW(query, path.c_str(), 0, &counter);
    PDH_FMT_COUNTERVALUE result{};
    if (status == ERROR_SUCCESS) status = PdhCollectQueryData(query);
    if (status == ERROR_SUCCESS) status = PdhGetFormattedCounterValue(counter, PDH_FMT_LARGE, nullptr, &result);
    PdhCloseQuery(query);
    if (status != ERROR_SUCCESS || (result.CStatus != PDH_CSTATUS_VALID_DATA && result.CStatus != PDH_CSTATUS_NEW_DATA)) return false;
    value = result.largeValue;
    return value >= 0;
}
static bool fingerprint(EVENT_TRACE_PROPERTIES* p, const GUID& guid, ULONG64 handle) {
    return guid_equal(p->Wnode.Guid, guid) && p->Wnode.HistoricalContext == handle && handle != 0;
}
static void print_query(const std::wstring& name, EVENT_TRACE_PROPERTIES* p, bool count_ok, LONGLONG count) {
    // Allowed names/GUID contain only ASCII and cannot require JSON escaping.
    std::wprintf(L"{\"name\":\"%ls\",\"guid\":\"%ls\",\"handle\":%llu,\"mode\":%lu,\"events_lost\":%lu,\"buffers_lost\":%lu,\"consumer_query_ok\":%ls,\"consumers\":%lld}\n",
        name.c_str(), guid_text(p->Wnode.Guid).c_str(), p->Wnode.HistoricalContext,
        p->LogFileMode, p->EventsLost, p->LogBuffersLost + p->RealTimeBuffersLost,
        count_ok ? L"true" : L"false", count_ok ? count : -1);
}
static int guarded_stop(const std::wstring& name, const GUID& expected, ULONG64 handle, ULONG expected_mode, bool mismatch_test = false) {
    Query first;
    auto rc = ControlTraceW(0, name.c_str(), first.props(), EVENT_TRACE_CONTROL_QUERY);
    if (rc != ERROR_SUCCESS) { std::fprintf(stderr, "query_failed=%lu\n", rc); return 2; }
    LONGLONG count = -1;
    bool count_ok = consumers(name, count);
    print_query(name, first.props(), count_ok, count);
    if (!fingerprint(first.props(), expected, handle) || !count_ok || count != 0 ||
        first.props()->LogFileMode != expected_mode || !(expected_mode & EVENT_TRACE_REAL_TIME_MODE)) {
        std::fprintf(stderr, "refused_fingerprint_or_consumer_state\n"); return 3;
    }
    if (mismatch_test) return 4;
    Query fresh;
    rc = ControlTraceW(0, name.c_str(), fresh.props(), EVENT_TRACE_CONTROL_QUERY);
    LONGLONG fresh_count = -1;
    if (rc != ERROR_SUCCESS || !fingerprint(fresh.props(), expected, handle) ||
        fresh.props()->LogFileMode != expected_mode || !(fresh.props()->LogFileMode & EVENT_TRACE_REAL_TIME_MODE) ||
        !consumers(name, fresh_count) || fresh_count != 0) {
        std::fprintf(stderr, "refused_fresh_state\n"); return 3;
    }
    // Windows exposes no atomic GUID compare-and-stop. This remains a reviewed
    // one-session intervention, not an OS-authenticated recovery mechanism.
    rc = ControlTraceW(handle, nullptr, fresh.props(), EVENT_TRACE_CONTROL_STOP);
    std::fprintf(stderr, "stop_result=%lu\n", rc);
    if (rc != ERROR_SUCCESS) return 5;
    Query after;
    rc = ControlTraceW(0, name.c_str(), after.props(), EVENT_TRACE_CONTROL_QUERY);
    std::fprintf(stderr, "post_stop_query=%lu\n", rc);
    return rc == ERROR_WMI_INSTANCE_NOT_FOUND ? 0 : 6;
}
static int self_test() {
    GUID nonce{};
    if (FAILED(CoCreateGuid(&nonce))) return 10;
    auto text = guid_text(nonce); std::wstring name = kOwnPrefix;
    for (auto c : text) if (c != L'{' && c != L'}' && c != L'-') name += static_cast<wchar_t>(std::towlower(c));
    Query setup; auto p = setup.props();
    p->Wnode.Flags = WNODE_FLAG_TRACED_GUID; p->Wnode.ClientContext = 1;
    p->Wnode.Guid = nonce;
    p->LogFileMode = EVENT_TRACE_REAL_TIME_MODE | EVENT_TRACE_INDEPENDENT_SESSION_MODE;
    p->BufferSize = 64; p->MinimumBuffers = 2; p->MaximumBuffers = 2;
    TRACEHANDLE handle{};
    auto rc = StartTraceW(&handle, name.c_str(), p);
    if (rc != ERROR_SUCCESS) { std::fprintf(stderr,"selftest_start=%lu\n",rc);return 11; }
    GUID expected = p->Wnode.Guid; GUID wrong = expected; wrong.Data1 ^= 1;
    int mismatch = guarded_stop(name, wrong, handle, p->LogFileMode);
    Query remained; auto intact = ControlTraceW(0, name.c_str(), remained.props(), EVENT_TRACE_CONTROL_QUERY);
    int result = (mismatch == 3 && intact == ERROR_SUCCESS && !allowed_stop(name)) ? guarded_stop(name, expected, handle, p->LogFileMode) : 12;
    // Only the session started in this invocation is eligible for emergency cleanup.
    if (result != 0) { Query cleanup; ControlTraceW(handle, nullptr, cleanup.props(), EVENT_TRACE_CONTROL_STOP); }
    std::fprintf(stderr,"selftest_result=%d\n",result);return result;
}
int wmain(int argc, wchar_t** argv) {
    if (argc == 2 && !wcscmp(argv[1], L"--self-test")) return self_test();
    bool query = argc == 3 && !wcscmp(argv[1], L"--query");
    bool stop = argc == 6 && !wcscmp(argv[1], L"--stop");
    if ((!query && !stop) || (query && !allowed_query(argv[2])) || (stop && !allowed_stop(argv[2]))) {
        std::fprintf(stderr,"usage: --query ALLOWED_NAME | --stop HISTORICAL_NAME EXPECTED_GUID DECIMAL_HANDLE DECIMAL_MODE | --self-test\n");return 64;
    }
    std::wstring name = argv[2];
    if (query) {
        Query q; auto rc=ControlTraceW(0,name.c_str(),q.props(),EVENT_TRACE_CONTROL_QUERY);
        if(rc!=ERROR_SUCCESS){std::fprintf(stderr,"query_failed=%lu\n",rc);return 2;}
        LONGLONG count=-1; bool ok=consumers(name,count);print_query(name,q.props(),ok,count);return ok?0:7;
    }
    GUID expected{}; ULONG64 handle{}; ULONG mode{};
    if (!strict_guid_arg(argv[3]) || FAILED(CLSIDFromString(argv[3], &expected)) || guid_equal(expected, GUID_NULL) ||
        !handle_arg(argv[4],handle) || !mode_arg(argv[5],mode) ||
        !guid_equal(expected, kHistoricalGuid) || handle != kHistoricalHandle || mode != kHistoricalMode) return 64;
    return guarded_stop(name,kHistoricalGuid,kHistoricalHandle,kHistoricalMode);
}
