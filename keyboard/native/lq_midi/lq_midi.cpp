// Linear QWERTY MIDI — Windows MIDI Services virtual device host.
// Built with MSVC + C++/WinRT against Windows.Devices.Midi2.

#include "lq_midi.h"

#include <windows.h>

#include <mutex>
#include <string>

#include <winrt/base.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Foundation.Collections.h>
#include <winrt/Windows.Devices.Midi2.h>
#include <winrt/Windows.Devices.Midi2.Enumeration.h>
#include <winrt/Windows.Devices.Midi2.Transports.Virtual.h>

using namespace winrt::Windows::Devices::Midi2;
using namespace winrt::Windows::Devices::Midi2::Enumeration;
using namespace winrt::Windows::Devices::Midi2::Transports::Virtual;

namespace {

constexpr wchar_t kDeviceName[] = L"Linear QWERTY MIDI";
constexpr wchar_t kProductInstanceId[] = L"linear-qwerty-midi";
constexpr wchar_t kManufacturer[] = L"Linear QWERTY MIDI";
constexpr wchar_t kDescription[] = L"QWERTY MIDI controller";
constexpr wchar_t kSessionName[] = L"Linear QWERTY MIDI";

std::mutex g_mu;
std::wstring g_last_error;
bool g_apartment_ready = false;
bool g_open = false;

MidiSession g_session{ nullptr };
MidiVirtualDevice g_device{ nullptr };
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
        if (!MidiVirtualDeviceManager::IsTransportAvailable())
        {
            set_error(L"Windows MIDI Services virtual device transport is not available.");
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
    g_device = nullptr;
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
    return ensure_service() ? 0 : 1;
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
        MidiDeclaredEndpointInfo endpointInfo;
        endpointInfo.HasStaticFunctionBlocks(true);
        endpointInfo.Name(kDeviceName);
        endpointInfo.ProductInstanceId(kProductInstanceId);
        endpointInfo.SupportsMidi10Protocol(true);
        endpointInfo.SupportsMidi20Protocol(false);
        endpointInfo.SupportsReceivingJitterReductionTimestamps(false);
        endpointInfo.SupportsSendingJitterReductionTimestamps(false);
        endpointInfo.SpecificationVersionMajor(1);
        endpointInfo.SpecificationVersionMinor(1);
        endpointInfo.DeclaredFunctionBlockCount(1);

        MidiVirtualDeviceCreationConfig creationConfig(
            kDeviceName,
            kDescription,
            kManufacturer,
            endpointInfo);
        creationConfig.CreateOnlyUmpEndpoints(false);

        MidiFunctionBlock block;
        block.Number(0);
        block.IsActive(true);
        block.Name(L"MIDI");
        block.FirstGroup(MidiGroup(static_cast<uint8_t>(0)));
        block.GroupCount(1);
        block.Direction(MidiFunctionBlockDirection::Bidirectional);
        block.RepresentsMidi10Connection(
            MidiFunctionBlockRepresentsMidi10Connection::YesBandwidthUnrestricted);
        creationConfig.FunctionBlocks().Append(block);

        g_device = MidiVirtualDeviceManager::CreateVirtualDevice(creationConfig);
        if (!g_device)
        {
            set_error(L"Could not create the Linear QWERTY MIDI virtual device.");
            close_locked();
            return 1;
        }

        g_session = MidiSession::Create(kSessionName);
        if (!g_session)
        {
            set_error(L"Could not create a Windows MIDI Services session.");
            close_locked();
            return 1;
        }

        g_connection = g_session.CreateEndpointConnection(g_device.DeviceEndpointDeviceId());
        if (!g_connection)
        {
            set_error(L"Could not connect to the Linear QWERTY MIDI device endpoint.");
            close_locked();
            return 1;
        }

        if (g_connection.AddMessageProcessingPlugin(g_device)
            != MidiMessageProcessingPluginAddResult::Succeeded)
        {
            set_error(L"Could not attach the virtual device plugin.");
            close_locked();
            return 1;
        }

        if (!g_connection.Open())
        {
            set_error(L"Could not open the Linear QWERTY MIDI device connection.");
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
