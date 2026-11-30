export declare function isValidUri(value: string): boolean;
export declare function isValidDateTime(value: string): boolean;
export declare const formats: Record<string, { type: "string"; validate: (value: string) => boolean }>;
