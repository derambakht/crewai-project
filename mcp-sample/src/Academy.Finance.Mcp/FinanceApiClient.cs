using System.Net;
using ModelContextProtocol;

namespace Academy.Finance.Mcp;

/// <summary>
/// کلاینت ساده برای فراخوانی API مالی. خروجی JSON همان‌طور که هست به مدل زبانی داده می‌شود.
/// </summary>
public class FinanceApiClient(HttpClient http)
{
    public async Task<string> GetAsync(string path, CancellationToken cancellationToken)
    {
        HttpResponseMessage response;
        try
        {
            response = await http.GetAsync(path, cancellationToken);
        }
        catch (HttpRequestException)
        {
            // McpException باعث می‌شود پیام خطا به صورت isError به کلاینت MCP برسد
            throw new McpException($"سرویس مالی در آدرس {http.BaseAddress} در دسترس نیست. ابتدا پروژه Academy.Finance.Api را اجرا کنید.");
        }

        var body = await response.Content.ReadAsStringAsync(cancellationToken);

        if (response.IsSuccessStatusCode)
            return body;

        // در خطاهای 404 و 400 متن پیام فارسی API برگردانده می‌شود
        if (response.StatusCode is HttpStatusCode.NotFound or HttpStatusCode.BadRequest)
            throw new McpException(body);

        throw new McpException($"خطای سرویس مالی: {(int)response.StatusCode} {response.ReasonPhrase}");
    }
}
