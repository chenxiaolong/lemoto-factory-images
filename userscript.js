// ==UserScript==
// @name        Show LSA authentication token
// @namespace   Violentmonkey Scripts
// @icon
// @version     1.0.0
//
// @match       https://lsa.lenovo.com/Tips/lenovoIdSuccess.html
// @grant       none
//
// @author      -
// @description
// ==/UserScript==

const realFetch = fetch;

fetch = async function(url, options) {
    if (url.startsWith('https://lsa.lenovo.com/Interface/user/oauth2/callback.jhtml')) {
        console.log('URL', url);

        try {
            const response = await realFetch(url);
            if (!response.ok) {
                throw new Error(`Bad callback response: ${response.status}: ${response}`);
            }

            const data = await response.json();

            if (data.code !== '0000') {
                throw new Error(`Unsuccessful response data: ${JSON.stringify(data)}`);
            }

            const softwareFixUrl = new URL(data.content);
            const authorization = softwareFixUrl.searchParams.get('Authorization');

            if (!authorization) {
                throw new Error(`URL has no authorization parameter: ${softwareFixUrl}`);
            }

            document.body.innerText = `API token: ${authorization}`;
        } catch (error) {
            document.body.innerText = `Failed to retrieve API token: ${error}`;
        }

        // We don't care what happens with the original page's JavaScript.
        throw new Error("Intentionally failing");
    }

    return realFetch.apply(this, arguments);
}
