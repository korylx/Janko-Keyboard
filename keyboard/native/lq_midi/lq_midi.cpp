// Linear QWERTY MIDI — Windows MIDI Services loopback host.
// Built with MSVC + C++/WinRT against Windows.Devices.Midi2.
// The loopback belongs to Windows, so closing this app does not remove the DAW port.

#include "lq_midi.h"

#include <windows.h>

#include <cwchar>
#include <cwctype>
#include <mutex>
#include <string>

#include <winrt/base.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Devices.Midi2.h>
#include <winrt/Windows.Devices.Midi2.Enumeration.h>
#include <winrt/Windows.Devices.Midi2.ServiceConfig.h>
#include <winrt/Windows.Devices.Midi2.Transports.BasicLoopback.h>
#include <winrt/Windows.Devices.Midi2.Transports.Loopback.h>

using namespace winrt::Windows::Devices::Midi2;
using namespace winrt::Windows::Devices::Midi2::Enumeration;
using namespace winrt::Windows::Devices::Midi2::ServiceConfig;
using namespace winrt::Windows::Devices::Midi2::Transports::BasicLoopback;
using namespace winrt::Windows::Devices::Midi2::Transports::Loopback;

namespace {

constexpr wchar_t kDeviceName[] = L"Linear QWERTY MIDI";
constexpr wchar_t kSendName[] = L"Linear QWERTY Out";
constexpr wchar_t kDescription[] = L"QWERTY MIDI controller";
constexpr wchar_t kSessionName[] = L"Linear QWERTY MIDI";
constexpr wchar_t kBasicUniqueId[] = L"linearqwertymidi";
constexpr wchar_t kUniqueIdA[] = L"linearqwertymidia";
constexpr wchar_t kUniqueIdB[] = L"linearqwertymidib";

std::mutex g_mu;
std::wstring g_last_error;
bool g_apartment_ready = false;
bool g_open = false;

MidiSession g_session{ nullptr };
MidiEndpointConnection g_connection{ nullptr };

void set_error(std::wstring message)
{
    g_last_error = std::move(message);
}

void set_error_hr(wchar_t const* prefix, winrt::hresult_error const& ex)
{
    g_last_error = prefix;
    g_last_error += L": ";
    g_last_error += ex.message().c_str();
}

bool names_equal(winrt::hstring const& value, wchar_t const* expected)
{
    return _wcsicmp(value.c_str(), expected) == 0;
}

bool contains_ci(winrt::hstring const& haystack, wchar_t const* needle)
{
    std::wstring text = haystack.c_str();
    std::wstring part = needle;
    for (auto& ch : text)
    {
        ch = static_cast<wchar_t>(towlower(ch));
    }
    for (auto& ch : part)
    {
        ch = static_cast<wchar_t>(towlower(ch));
    }
    return text.find(part) != std::wstring::npos;
}

bool windows_build_ok()
{
    OSVERSIONINFOW info{};
    info.dwOSVersionInfoSize = sizeof(info);
    using RtlGetVersionFn = LONG(WINAPI*)(OSVERSIONINFOW*);
    HMODULE ntdll = GetModuleHandleW(L"ntdll.dll");
    if (!ntdll)
    {
        return false;
    }
    auto rtl = reinterpret_cast<RtlGetVersionFn>(GetProcAddress(ntdll, "RtlGetVersion"));
    if (!rtl || rtl(&info) != 0)
    {
        return false;
    }
    return info.dwBuildNumber >= 26200;
}

bool ensure_apartment()
{
    if (g_apartment_ready)
    {
        return true;
    }
    try
    {
        winrt::init_apartment(winrt::apartment_type::multi_threaded);
        g_apartment_ready = true;
        return true;
    }
    catch (winrt::hresult_error const& ex)
    {
        // Already initialized on this thread is fine.
        if (ex.code() == RPC_E_CHANGED_MODE || ex.code() == S_FALSE)
        {
            g_apartment_ready = true;
            return true;
        }
        set_error_hr(L"WinRT apartment init failed", ex);
        return false;
    }
}

bool basic_transport_available()
{
    try
    {
        return MidiBasicLoopbackManager::IsTransportAvailable();
    }
    catch (...)
    {
        return false;
    }
}

bool pair_transport_available()
{
    try
    {
        return MidiLoopbackManager::IsTransportAvailable();
    }
    catch (...)
    {
        return false;
    }
}

bool ensure_service()
{
    if (!windows_build_ok())
    {
        set_error(L"Linear QWERTY MIDI requires 64-bit Windows 11 25H2 or later.");
        return false;
    }
    if (!ensure_apartment())
    {
        return false;
    }
    try
    {
        if (MidiApi::GetCurrentlySelectedApiMode() != MidiApiMode::FullWindowsMidiServicesMode)
        {
            set_error(
                L"Windows MIDI Services is not in full mode. "
                L"Turn off Legacy MIDI mode, then relaunch.");
            return false;
        }
        if (!MidiApi::EnsureServiceAvailable())
        {
            set_error(
                L"Windows MIDI Services is not available. "
                L"Update Windows 11 25H2, then relaunch.");
            return false;
        }
        if (!basic_transport_available() && !pair_transport_available())
        {
            set_error(
                L"Windows MIDI Services loopback transport is not available. "
                L"Update Windows 11 25H2, then relaunch.");
            return false;
        }
        return true;
    }
    catch (winrt::hresult_error const& ex)
    {
        set_error_hr(
            L"Windows MIDI Services API is missing. Update Windows 11 25H2",
            ex);
        return false;
    }
}

template <typename Config>
void try_save(Config const& config)
{
    try
    {
        MidiServiceTransportPluginConfigManager::EnsureConfigurationFile();
    }
    catch (...)
    {
    }
    try
    {
        // Access denied is expected for a normal user. The running loopback still works.
        MidiServiceTransportPluginConfigManager::SaveUpdate(config);
    }
    catch (...)
    {
    }
}

MidiBasicLoopbackEntry find_basic_loopback()
{
    try
    {
        for (auto const& entry : MidiBasicLoopbackManager::GetActiveLoopbackEntries())
        {
            if (!entry)
            {
                continue;
            }
            if (names_equal(entry.Name(), kDeviceName)
                || contains_ci(entry.EndpointDeviceId(), kBasicUniqueId))
            {
                return entry;
            }
        }
    }
    catch (...)
    {
    }
    return nullptr;
}

bool basic_loopback_saved()
{
    try
    {
        for (auto const& saved : MidiBasicLoopbackManager::GetSavedLoopbackEntries())
        {
            if (!saved || !saved.EndpointDefinition())
            {
                continue;
            }
            auto definition = saved.EndpointDefinition();
            if (names_equal(definition.UniqueId(), kBasicUniqueId)
                || names_equal(definition.Name(), kDeviceName))
            {
                return true;
            }
        }
    }
    catch (...)
    {
    }
    return false;
}

void prepare_basic_loopback(MidiBasicLoopbackEntry const& entry)
{
    if (!entry)
    {
        return;
    }
    try
    {
        if (entry.IsMuted() || entry.IsMutedForFeedback())
        {
            MidiBasicLoopbackManager::UnmuteLoopback(entry.AssociationId());
        }
        if (MidiBasicLoopbackManager::IsFeedbackProtectionAvailable())
        {
            MidiBasicLoopbackManager::SetFeedbackProtection(
                entry.AssociationId(),
                MidiBasicLoopbackFeedbackProtection::Off);
        }
    }
    catch (...)
    {
    }
}

MidiBasicLoopbackCreationConfig make_basic_config()
{
    MidiBasicLoopbackEndpointDefinition definition(kDeviceName, kDescription, kBasicUniqueId);
    MidiBasicLoopbackCreationConfig config(definition);
    config.IsMuted(false);
    config.FeedbackProtection(MidiBasicLoopbackFeedbackProtection::Off);
    return config;
}

winrt::hstring ensure_basic_loopback()
{
    auto entry = find_basic_loopback();
    if (!entry && basic_loopback_saved())
    {
        for (int i = 0; i < 20 && !entry; ++i)
        {
            Sleep(50);
            entry = find_basic_loopback();
        }
    }

    MidiBasicLoopbackCreationConfig created{ nullptr };
    if (!entry)
    {
        created = make_basic_config();
        auto response = MidiBasicLoopbackManager::CreateTransientLoopback(created);
        if (response && response.Success() && response.CreatedLoopbackEntry())
        {
            entry = response.CreatedLoopbackEntry();
        }
        else
        {
            entry = find_basic_loopback();
            if (!entry)
            {
                std::wstring message = L"Could not create the Linear QWERTY MIDI loopback.";
                if (response && !response.ErrorMessage().empty())
                {
                    message += L" ";
                    message += response.ErrorMessage().c_str();
                }
                set_error(std::move(message));
                return {};
            }
        }
    }

    prepare_basic_loopback(entry);
    if (!basic_loopback_saved())
    {
        try_save(created ? created : make_basic_config());
    }
    if (!entry || entry.EndpointDeviceId().empty())
    {
        set_error(L"Linear QWERTY MIDI loopback has no endpoint id.");
        return {};
    }
    return entry.EndpointDeviceId();
}

MidiLoopbackEntry find_pair_loopback()
{
    try
    {
        for (auto const& entry : MidiLoopbackManager::GetActiveLoopbackEntries())
        {
            if (!entry || !entry.EndpointB())
            {
                continue;
            }
            auto sideB = entry.EndpointB();
            if (names_equal(sideB.Name(), kDeviceName)
                || contains_ci(sideB.EndpointDeviceId(), kUniqueIdB))
            {
                return entry;
            }
        }
    }
    catch (...)
    {
    }
    return nullptr;
}

bool pair_loopback_saved()
{
    try
    {
        for (auto const& saved : MidiLoopbackManager::GetSavedLoopbackEntries())
        {
            if (!saved || !saved.EndpointDefinitionB())
            {
                continue;
            }
            auto definition = saved.EndpointDefinitionB();
            if (names_equal(definition.UniqueId(), kUniqueIdB)
                || names_equal(definition.Name(), kDeviceName))
            {
                return true;
            }
        }
    }
    catch (...)
    {
    }
    return false;
}

void prepare_pair_loopback(MidiLoopbackEntry const& entry)
{
    if (!entry)
    {
        return;
    }
    try
    {
        if (entry.IsMuted() || entry.IsMutedForFeedback())
        {
            MidiLoopbackManager::UnmuteLoopback(entry.AssociationId());
        }
        if (MidiLoopbackManager::IsFeedbackProtectionAvailable())
        {
            MidiLoopbackManager::SetFeedbackProtection(
                entry.AssociationId(),
                MidiLoopbackFeedbackProtection::Off);
        }
    }
    catch (...)
    {
    }
}

MidiLoopbackCreationConfig make_pair_config()
{
    MidiLoopbackEndpointDefinition definitionA(kSendName, kDescription, kUniqueIdA);
    MidiLoopbackEndpointDefinition definitionB(kDeviceName, kDescription, kUniqueIdB);
    definitionA.CreateOnlyUmpEndpoint(false);
    definitionB.CreateOnlyUmpEndpoint(false);
    MidiLoopbackCreationConfig config(definitionA, definitionB);
    config.IsMuted(false);
    config.FeedbackProtection(MidiLoopbackFeedbackProtection::Off);
    return config;
}

winrt::hstring ensure_pair_loopback()
{
    auto entry = find_pair_loopback();
    if (!entry && pair_loopback_saved())
    {
        for (int i = 0; i < 20 && !entry; ++i)
        {
            Sleep(50);
            entry = find_pair_loopback();
        }
    }

    MidiLoopbackCreationConfig created{ nullptr };
    if (!entry)
    {
        created = make_pair_config();
        auto response = MidiLoopbackManager::CreateTransientLoopback(created);
        if (response && response.Success() && response.CreatedLoopbackEntry())
        {
            entry = response.CreatedLoopbackEntry();
        }
        else
        {
            entry = find_pair_loopback();
            if (!entry)
            {
                std::wstring message = L"Could not create the Linear QWERTY MIDI loopback.";
                if (response && !response.ErrorMessage().empty())
                {
                    message += L" ";
                    message += response.ErrorMessage().c_str();
                }
                set_error(std::move(message));
                return {};
            }
        }
    }

    prepare_pair_loopback(entry);
    if (!pair_loopback_saved())
    {
        try_save(created ? created : make_pair_config());
    }
    if (!entry || !entry.EndpointA() || entry.EndpointA().EndpointDeviceId().empty())
    {
        set_error(L"Linear QWERTY MIDI loopback has no send endpoint.");
        return {};
    }
    return entry.EndpointA().EndpointDeviceId();
}

winrt::hstring ensure_loopback()
{
    if (basic_transport_available())
    {
        return ensure_basic_loopback();
    }
    if (pair_transport_available())
    {
        return ensure_pair_loopback();
    }
    set_error(
        L"Windows MIDI Services loopback transport is not available. "
        L"Update Windows 11 25H2, then relaunch.");
    return {};
}

uint32_t short_msg_to_ump(uint32_t packed)
{
    uint32_t status = packed & 0xFFu;
    uint32_t data1 = (packed >> 8) & 0xFFu;
    uint32_t data2 = (packed >> 16) & 0xFFu;
    uint32_t opcode = status & 0xF0u;
    // MIDI 1.0 channel voice UMP: mt=2, group=0, status, data1, data2.
    if (opcode == 0xC0u || opcode == 0xD0u)
    {
        data2 = 0;
    }
    return (0x2u << 28) | (status << 16) | (data1 << 8) | data2;
}

void close_locked()
{
    if (g_connection)
    {
        try
        {
            if (g_session)
            {
                g_session.DisconnectEndpointConnection(g_connection.ConnectionId());
            }
        }
        catch (...)
        {
        }
        g_connection = nullptr;
    }
    if (g_session)
    {
        try
        {
            g_session.Close();
        }
        catch (...)
        {
        }
        g_session = nullptr;
    }
    g_open = false;
}

}  // namespace

extern "C" const wchar_t* lq_midi_device_name(void)
{
    return kDeviceName;
}

extern "C" const wchar_t* lq_midi_last_error(void)
{
    return g_last_error.c_str();
}

extern "C" int lq_midi_probe(void)
{
    std::lock_guard<std::mutex> lock(g_mu);
    g_last_error.clear();
    if (!ensure_service())
    {
        return 1;
    }
    return ensure_loopback().empty() ? 1 : 0;
}

extern "C" int lq_midi_open(void)
{
    std::lock_guard<std::mutex> lock(g_mu);
    g_last_error.clear();
    if (g_open)
    {
        return 0;
    }
    if (!ensure_service())
    {
        return 1;
    }

    try
    {
        auto endpointId = ensure_loopback();
        if (endpointId.empty())
        {
            return 1;
        }

        g_session = MidiSession::Create(kSessionName);
        if (!g_session)
        {
            set_error(L"Could not create a Windows MIDI Services session.");
            close_locked();
            return 1;
        }

        g_connection = g_session.CreateEndpointConnection(endpointId);
        if (!g_connection)
        {
            set_error(L"Could not connect to the Linear QWERTY MIDI loopback.");
            close_locked();
            return 1;
        }

        if (!g_connection.Open())
        {
            set_error(L"Could not open the Linear QWERTY MIDI loopback connection.");
            close_locked();
            return 1;
        }

        g_open = true;
        return 0;
    }
    catch (winrt::hresult_error const& ex)
    {
        set_error_hr(L"Windows MIDI Services open failed", ex);
        close_locked();
        return 1;
    }
}

extern "C" int lq_midi_send_short(uint32_t packed_short_msg)
{
    std::lock_guard<std::mutex> lock(g_mu);
    if (!g_open || !g_connection)
    {
        set_error(L"Linear QWERTY MIDI device is not open.");
        return 1;
    }
    try
    {
        auto result = g_connection.SendSingleMessageWords(
            MidiClock::TimestampConstantSendImmediately(),
            short_msg_to_ump(packed_short_msg));
        if (MidiEndpointConnection::SendMessageFailed(result))
        {
            set_error(L"Windows MIDI Services send failed.");
            return 1;
        }
        return 0;
    }
    catch (winrt::hresult_error const& ex)
    {
        set_error_hr(L"Windows MIDI Services send failed", ex);
        return 1;
    }
}

extern "C" int lq_midi_close(void)
{
    std::lock_guard<std::mutex> lock(g_mu);
    close_locked();
    return 0;
}
